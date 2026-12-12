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


def _check_directml(is_ru: bool) -> DiagnosticItem:
    title = "DirectML GPU"
    try:
        from modules.cleaner.core_directml import DirectMLManager
        if DirectMLManager.is_ready:
            return DiagnosticItem("directml", "ok", title, "Готов" if is_ru else "Ready")
        err = DirectMLManager.error_msg or ("не инициализирован" if is_ru else "not initialized")
        hint = (
            "ИИ-поиск будет работать на CPU (медленнее). Проверьте драйверы видеокарты и onnxruntime-directml."
            if is_ru
            else "AI search will fall back to CPU. Check GPU drivers and onnxruntime-directml."
        )
        return DiagnosticItem("directml", "warn", title, f"CPU ({err})", hint)
    except Exception as e:
        return DiagnosticItem(
            "directml",
            "warn",
            title,
            "Недоступен" if is_ru else "Unavailable",
            str(e),
        )


def _check_ai_models(is_ru: bool) -> DiagnosticItem:
    title = "Модели нейросетей" if is_ru else "AI Models"
    try:
        models_dir = get_models_dir()
        if not os.path.isdir(models_dir):
            hint = (
                "Нажмите «Скачать модели» слева, чтобы включить ИИ-поиск и распознавание лиц."
                if is_ru
                else "Click 'Download Models' on the left to enable AI search."
            )
            return DiagnosticItem("ai_models", "warn", title, "Не найдены" if is_ru else "Missing", hint)
        found = 0
        for _, _, files in os.walk(models_dir):
            found += sum(1 for f in files if f.lower().endswith((".onnx", ".bin", ".pt")))
        if found > 0:
            return DiagnosticItem(
                "ai_models",
                "ok",
                title,
                f"Найдено файлов: {found}" if is_ru else f"Model files: {found}",
            )
        hint = (
            "Папка моделей пуста. Нажмите «Скачать модели» слева."
            if is_ru
            else "Models folder is empty. Click 'Download Models' on the left."
        )
        return DiagnosticItem("ai_models", "warn", title, "Папка пуста" if is_ru else "Empty", hint)
    except Exception as e:
        return DiagnosticItem("ai_models", "error", title, "Ошибка проверки" if is_ru else "Check failed", str(e))


def _check_ffmpeg(is_ru: bool) -> DiagnosticItem:
    title = "FFmpeg / ffprobe"
    try:
        from modules.editor.ffmpeg_downloader import check_ffmpeg_available
        is_ready, exe_path = check_ffmpeg_available()
        if not is_ready or not exe_path:
            hint = (
                "Нажмите «Скачать кодеки» слева, чтобы включить работу с видео и аудио."
                if is_ru
                else "Click 'Download Codecs' on the left to enable video/audio tools."
            )
            return DiagnosticItem("ffmpeg", "error", title, "Не найден" if is_ru else "Not found", hint)

        kwargs = {"capture_output": True, "text": True, "timeout": 5}
        if os.name == "nt":
            kwargs["creationflags"] = CREATE_NO_WINDOW
        res = subprocess.run([exe_path, "-version"], **kwargs)
        if res.returncode != 0:
            code_hex = f"0x{res.returncode & 0xFFFFFFFF:08X}"
            hint = (
                f"FFmpeg завершился с кодом {code_hex}. Часто причина — права Low Mandatory Level (icacls) "
                "или блокировка антивирусом."
                if is_ru
                else f"FFmpeg exited with code {code_hex}. Check icacls integrity level or antivirus."
            )
            return DiagnosticItem("ffmpeg", "error", title, f"Ошибка запуска ({code_hex})" if is_ru else f"Launch error ({code_hex})", hint)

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
        hint = (
            "Отказано в доступе к ffmpeg.exe. Проверьте права папки (icacls) и исключения антивируса."
            if is_ru
            else "Permission denied executing ffmpeg.exe. Check folder ACLs and antivirus exclusions."
        )
        return DiagnosticItem("ffmpeg", "error", title, "Нет доступа" if is_ru else "Permission denied", hint)
    except Exception as e:
        return DiagnosticItem("ffmpeg", "error", title, "Ошибка" if is_ru else "Error", str(e))


def _check_app_acl(is_ru: bool) -> DiagnosticItem:
    title = "Права папки (icacls)" if is_ru else "Folder ACL (icacls)"
    if os.name != "nt":
        return DiagnosticItem("app_acl", "ok", title, "N/A (не Windows)" if is_ru else "N/A (non-Windows)")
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
            hint = (
                f"Обнаружен Low Mandatory Level на папке программы.\n"
                f"Выполните от администратора:\nicacls \"{app_dir}\" /setintegritylevel \"(OI)(CI)M\""
                if is_ru
                else f"Low Mandatory Level detected on app folder.\nRun as admin:\nicacls \"{app_dir}\" /setintegritylevel \"(OI)(CI)M\""
            )
            return DiagnosticItem("app_acl", "error", title, "Low Mandatory Level", hint)
        if has_deny:
            hint = (
                f"В правах папки найдены запреты (DENY).\n"
                f"При проблемах с FFmpeg выполните от администратора:\nicacls \"{app_dir}\" /reset"
                if is_ru
                else f"DENY rules detected on app folder.\nRun as admin if FFmpeg fails:\nicacls \"{app_dir}\" /reset"
            )
            return DiagnosticItem("app_acl", "warn", title, "Найдены запреты DENY" if is_ru else "DENY rules found", hint)
        return DiagnosticItem("app_acl", "ok", title, "Нормальные права (Medium+)" if is_ru else "Normal (Medium+)")
    except Exception as e:
        return DiagnosticItem("app_acl", "warn", title, "Не проверено" if is_ru else "Not checked", str(e))


def _check_temp_dir(is_ru: bool) -> DiagnosticItem:
    title = "Временная папка (%TEMP%)" if is_ru else "Temp folder (%TEMP%)"
    tmp_dir = tempfile.gettempdir()
    test_path = None
    try:
        fd, test_path = tempfile.mkstemp(prefix="mk_diag_", dir=tmp_dir)
        os.write(fd, b"ok")
        os.close(fd)
        os.remove(test_path)
        return DiagnosticItem("temp_dir", "ok", title, "Запись доступна" if is_ru else "Writable")
    except Exception as e:
        if test_path and os.path.exists(test_path):
            try:
                os.remove(test_path)
            except OSError:
                pass
        hint = (
            "Программа не может создавать временные файлы. Проверьте права на %TEMP% и антивирус."
            if is_ru
            else "Cannot write to %TEMP%. Check folder permissions and antivirus."
        )
        return DiagnosticItem("temp_dir", "error", title, "Ошибка записи" if is_ru else "Not writable", f"{hint}\n({e})")


def _check_disk_space(is_ru: bool) -> DiagnosticItem:
    title = "Свободное место" if is_ru else "Free Disk Space"
    try:
        app_free = shutil.disk_usage(get_app_data_dir()).free
        tmp_free = shutil.disk_usage(tempfile.gettempdir()).free
        min_free = min(app_free, tmp_free)
        summary = f"App: {format_size(app_free)} • %TEMP%: {format_size(tmp_free)}"
        if min_free < 200 * 1024 * 1024:
            hint = (
                "Критически мало места (< 200 МБ). Конвертация и работа с кэшем могут падать."
                if is_ru
                else "Critically low disk space (< 200 MB). Encoding and caching may fail."
            )
            return DiagnosticItem("disk_space", "error", title, summary, hint)
        if min_free < 1024 * 1024 * 1024:
            hint = (
                "Мало свободного места (< 1 ГБ). Освободите диск перед обработкой крупных видео."
                if is_ru
                else "Low disk space (< 1 GB). Free space before encoding large videos."
            )
            return DiagnosticItem("disk_space", "warn", title, summary, hint)
        return DiagnosticItem("disk_space", "ok", title, summary)
    except Exception as e:
        return DiagnosticItem("disk_space", "warn", title, "Не удалось проверить" if is_ru else "Check failed", str(e))


def run_system_diagnostics() -> list[DiagnosticItem]:
    is_ru = AppContext.is_ru()
    return [
        _check_directml(is_ru),
        _check_ai_models(is_ru),
        _check_ffmpeg(is_ru),
        _check_app_acl(is_ru),
        _check_temp_dir(is_ru),
        _check_disk_space(is_ru),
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
