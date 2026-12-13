"""Фоновая диагностика окружения Media Keeper (права icacls, FFmpeg, %TEMP%, место, GPU, ИИ-модели)."""

from dataclasses import dataclass
import os
import shutil
import subprocess
import sys
import tempfile
import logging
from PyQt6.QtCore import QThread, pyqtSignal

from config import AppContext
from logic_paths import get_app_data_dir, get_models_dir, get_ffmpeg_bin_dir
from utils_common import format_size

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@dataclass
class DiagnosticItem:
    key: str
    status: str  # "ok" | "warn" | "error"
    title: str
    summary: str
    hint: str = ""


def _check_directml() -> DiagnosticItem:
    title = "DirectML GPU"
    try:
        from modules.cleaner.core_directml import DirectMLManager
        if DirectMLManager.is_ready:
            return DiagnosticItem("directml", "ok", title, AppContext.tr("diag_dml_ready"))
        err = DirectMLManager.error_msg or AppContext.tr("diag_dml_not_init")
        return DiagnosticItem("directml", "warn", title, f"CPU ({err})", AppContext.tr("diag_dml_hint"))
    except Exception as e:
        return DiagnosticItem("directml", "warn", title, AppContext.tr("diag_dml_unavailable"), str(e))


def _check_ai_models() -> DiagnosticItem:
    title = AppContext.tr("diag_models_title")
    try:
        models_dir = get_models_dir()
        if not os.path.isdir(models_dir):
            return DiagnosticItem(
                "ai_models", "warn", title, AppContext.tr("diag_models_missing"), AppContext.tr("diag_models_missing_hint")
            )
        found = 0
        for _, _, files in os.walk(models_dir):
            found += sum(1 for f in files if f.lower().endswith((".onnx", ".bin", ".pt")))
        if found > 0:
            return DiagnosticItem(
                "ai_models", "ok", title, AppContext.tr("diag_models_found").format(count=found)
            )
        return DiagnosticItem(
            "ai_models", "warn", title, AppContext.tr("diag_models_empty"), AppContext.tr("diag_models_empty_hint")
        )
    except Exception as e:
        return DiagnosticItem("ai_models", "error", title, AppContext.tr("diag_models_error"), str(e))


def _check_ffmpeg() -> DiagnosticItem:
    title = "FFmpeg / ffprobe"
    try:
        from modules.editor.ffmpeg_downloader import check_ffmpeg_available
        is_ready, exe_path = check_ffmpeg_available()
        if not is_ready or not exe_path:
            return DiagnosticItem(
                "ffmpeg", "error", title, AppContext.tr("diag_ffmpeg_missing"), AppContext.tr("diag_ffmpeg_missing_hint")
            )

        kwargs = {"capture_output": True, "text": True, "timeout": 5}
        if os.name == "nt":
            kwargs["creationflags"] = CREATE_NO_WINDOW
        res = subprocess.run([exe_path, "-version"], **kwargs)
        if res.returncode != 0:
            code_hex = f"0x{res.returncode & 0xFFFFFFFF:08X}"
            return DiagnosticItem(
                "ffmpeg",
                "error",
                title,
                AppContext.tr("diag_ffmpeg_launch_err").format(code=code_hex),
                AppContext.tr("diag_ffmpeg_launch_hint").format(code=code_hex),
            )

        first_line = (res.stdout or "").splitlines()[0] if res.stdout else "OK"
        version_short = first_line.split("Copyright")[0].strip()
        hw_list = []
        try:
            enc_res = subprocess.run([exe_path, "-hide_banner", "-encoders"], **kwargs)
            enc_out = enc_res.stdout or ""
            for tag, label in (("h264_nvenc", "NVENC"), ("h264_amf", "AMF"), ("h264_qsv", "QSV")):
                if tag in enc_out:
                    hw_list.append(label)
        except Exception as e:
            logging.debug(f"[Diagnostics] Could not probe FFmpeg encoders: {e}")

        summary = version_short
        if hw_list:
            summary += f" • {', '.join(hw_list)}"
        return DiagnosticItem("ffmpeg", "ok", title, summary)
    except PermissionError:
        return DiagnosticItem(
            "ffmpeg", "error", title, AppContext.tr("diag_ffmpeg_denied"), AppContext.tr("diag_ffmpeg_denied_hint")
        )
    except Exception as e:
        return DiagnosticItem("ffmpeg", "error", title, AppContext.tr("diag_ffmpeg_err"), str(e))


def _check_app_acl() -> DiagnosticItem:
    title = AppContext.tr("diag_acl_title")
    if os.name != "nt":
        return DiagnosticItem("app_acl", "ok", title, AppContext.tr("diag_acl_na"))
    app_dir = os.path.dirname(get_ffmpeg_bin_dir()) or get_app_data_dir()
    try:
        res = subprocess.run(
            ["icacls", app_dir],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        out = (res.stdout or "") + (res.stderr or "")
        out_lower = out.lower()
        has_low = "low mandatory level" in out_lower or "низкий обязательный уровень" in out_lower
        has_deny = "(deny)" in out_lower or "(отказ)" in out_lower
        if has_low:
            return DiagnosticItem(
                "app_acl", "error", title, "Low Mandatory Level", AppContext.tr("diag_acl_low_hint").format(dir=app_dir)
            )
        if has_deny:
            return DiagnosticItem(
                "app_acl",
                "warn",
                title,
                AppContext.tr("diag_acl_deny"),
                AppContext.tr("diag_acl_deny_hint").format(dir=app_dir),
            )
        return DiagnosticItem("app_acl", "ok", title, AppContext.tr("diag_acl_ok"))
    except Exception as e:
        return DiagnosticItem("app_acl", "warn", title, AppContext.tr("diag_acl_unchecked"), str(e))


def _check_temp_dir() -> DiagnosticItem:
    title = AppContext.tr("diag_temp_title")
    tmp_dir = tempfile.gettempdir()
    test_path = None
    try:
        fd, test_path = tempfile.mkstemp(prefix="mk_diag_", dir=tmp_dir)
        os.write(fd, b"ok")
        os.close(fd)
        os.remove(test_path)
        return DiagnosticItem("temp_dir", "ok", title, AppContext.tr("diag_temp_ok"))
    except Exception as e:
        if test_path and os.path.exists(test_path):
            try:
                os.remove(test_path)
            except OSError:
                pass
        return DiagnosticItem(
            "temp_dir", "error", title, AppContext.tr("diag_temp_err"), f"{AppContext.tr('diag_temp_hint')}\n({e})"
        )


def _check_disk_space() -> DiagnosticItem:
    title = AppContext.tr("diag_disk_title")
    try:
        app_free = shutil.disk_usage(get_app_data_dir()).free
        tmp_free = shutil.disk_usage(tempfile.gettempdir()).free
        min_free = min(app_free, tmp_free)
        summary = f"App: {format_size(app_free)} • %TEMP%: {format_size(tmp_free)}"
        if min_free < 200 * 1024 * 1024:
            return DiagnosticItem("disk_space", "error", title, summary, AppContext.tr("diag_disk_err_hint"))
        if min_free < 1024 * 1024 * 1024:
            return DiagnosticItem("disk_space", "warn", title, summary, AppContext.tr("diag_disk_warn_hint"))
        return DiagnosticItem("disk_space", "ok", title, summary)
    except Exception as e:
        return DiagnosticItem("disk_space", "warn", title, AppContext.tr("diag_disk_unchecked"), str(e))


def run_system_diagnostics() -> list[DiagnosticItem]:
    return [
        _check_directml(),
        _check_ai_models(),
        _check_ffmpeg(),
        _check_app_acl(),
        _check_temp_dir(),
        _check_disk_space(),
    ]


def format_diagnostics_report(results: list[DiagnosticItem]) -> str:
    py_ver = sys.version.split()[0]
    lines = [
        f"Media Keeper Diagnostics (Python {py_ver}, {sys.platform})",
        "-" * 48,
    ]
    icon_map = {"ok": "[OK]", "warn": "[WARN]", "error": "[ERR]"}
    for item in results:
        lines.append(f"{icon_map.get(item.status, '[?]')} {item.title}: {item.summary}")
        if item.hint:
            for h_line in item.hint.splitlines():
                lines.append(f"    -> {h_line}")
    return "\n".join(lines)


class SystemDiagnosticsWorker(QThread):
    finished_diagnostics = pyqtSignal(list)

    def run(self):
        results = run_system_diagnostics()
        self.finished_diagnostics.emit(results)
