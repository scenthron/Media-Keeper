"""Фоновые потоки сканирования, индексации и защиты от OFFLINE-облаков."""

import ctypes
import hashlib
import io
import os
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageOps
from PyQt6.QtCore import QThread, pyqtSignal

from utils_extensions import AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS
from utils_io import ensure_long_path, safe_path_exists

_FILE_ATTRIBUTE_OFFLINE = 0x00001000
_FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
_FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000
_OFFLINE_MASK = _FILE_ATTRIBUTE_OFFLINE | _FILE_ATTRIBUTE_RECALL_ON_OPEN | _FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS


def is_cloud_offline_file(path: str) -> bool:
    """Проверяет системные атрибуты Windows: файл лежит только в облаке (заглушка)."""
    if sys.platform != "win32":
        return False
    try:
        attrs = ctypes.windll.kernel32.GetFileAttributesW(ensure_long_path(path))
        if attrs == -1:
            return False
        return bool(attrs & _OFFLINE_MASK)
    except Exception:
        return False


def detect_mime_category(ext: str) -> str:
    el = ext.lower()
    if el in IMAGE_EXTS:
        return "image"
    if el in VIDEO_EXTS:
        return "video"
    if el in AUDIO_EXTS:
        return "audio"
    return "other"


def compute_fast_hash(path: str) -> str:
    """Быстрый частичный MD5-хэш (как в Клинере: ≤8 КБ целиком, иначе первые 4 КБ + последние 4 КБ)."""
    clean = ensure_long_path(path)
    size = os.path.getsize(clean)
    h = hashlib.md5()
    with open(clean, "rb") as f:
        if size <= 8192:
            h.update(f.read())
        else:
            h.update(f.read(4096))
            f.seek(-4096, os.SEEK_END)
            h.update(f.read(4096))
    return h.hexdigest()


# Алиас для совместимости с существующими вызовами
compute_md5 = compute_fast_hash


def _extract_image_info(path: str) -> Dict[str, Any]:
    info: Dict[str, Any] = {"width": 0, "height": 0, "media_taken_at": "", "thumbnail_blob": None}
    try:
        with open(ensure_long_path(path), "rb") as f:
            with Image.open(f) as img:
                try:
                    exif = img.getexif()
                    raw_dt = exif.get(36867) or exif.get(306)
                    if raw_dt and isinstance(raw_dt, str) and len(raw_dt) >= 10:
                        info["media_taken_at"] = raw_dt[:10].replace(":", "-")
                except Exception:
                    pass
                img_t = ImageOps.exif_transpose(img)
                info["width"], info["height"] = img_t.size
                thumb = img_t.copy()
                thumb.thumbnail((240, 160), Image.Resampling.LANCZOS)
                if thumb.mode not in ("RGB", "L"):
                    thumb = thumb.convert("RGB")
                buf = io.BytesIO()
                thumb.save(buf, format="JPEG", quality=80)
                info["thumbnail_blob"] = buf.getvalue()
    except Exception:
        pass
    return info


def _extract_video_info(path: str) -> Dict[str, Any]:
    """Извлекает разрешение, длительность и JPEG-миниатюру видео (FFmpeg + OpenCV fallback)."""
    info: Dict[str, Any] = {"width": 0, "height": 0, "duration_sec": 0.0, "thumbnail_blob": None}
    clean_path = ensure_long_path(path)

    # 1. Быстрая попытка получить кадр через FFmpeg
    try:
        import subprocess
        from logic_paths import get_ffmpeg_exe

        ffmpeg = get_ffmpeg_exe()
        if ffmpeg and os.path.exists(ffmpeg):
            startupinfo = None
            if os.name == "nt":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            for seek in ("00:00:00.500", "00:00:00"):
                cmd = [
                    ffmpeg, "-y", "-ss", seek, "-i", clean_path,
                    "-frames:v", "1", "-pix_fmt", "yuvj420p",
                    "-f", "image2pipe", "-vcodec", "mjpeg", "-",
                ]
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=startupinfo)
                try:
                    stdout, _ = proc.communicate(timeout=4)
                    if proc.returncode == 0 and stdout:
                        with Image.open(io.BytesIO(stdout)) as img:
                            info["width"], info["height"] = img.size
                            thumb = img.copy()
                            thumb.thumbnail((240, 160), Image.Resampling.LANCZOS)
                            if thumb.mode != "RGB":
                                thumb = thumb.convert("RGB")
                            buf = io.BytesIO()
                            thumb.save(buf, format="JPEG", quality=80)
                            info["thumbnail_blob"] = buf.getvalue()
                        break
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
    except Exception:
        pass

    # 2. Метаданные (длительность/размер) и резервный кадр через OpenCV
    try:
        import cv2

        cap = cv2.VideoCapture(clean_path)
        if cap.isOpened():
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
            if w > 0 and h > 0:
                info["width"], info["height"] = w, h
            if fps > 0 and frames > 0:
                info["duration_sec"] = round(frames / fps, 2)
            if info["thumbnail_blob"] is None:
                ret, frame = cap.read()
                if ret and frame is not None:
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    img = Image.fromarray(rgb)
                    img.thumbnail((240, 160), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=80)
                    info["thumbnail_blob"] = buf.getvalue()
            cap.release()
    except Exception:
        pass

    return info


def extract_file_metadata(path: str, skip_hash_if_offline: bool = True) -> Dict[str, Any]:
    """Снимает метаданные локального файла (не скачивая OFFLINE-заглушки)."""
    norm = os.path.abspath(path)
    ext = os.path.splitext(norm)[1].lower()
    mime = detect_mime_category(ext)
    offline = is_cloud_offline_file(norm)
    try:
        st = os.stat(ensure_long_path(norm))
        size = int(st.st_size)
        mtime_str = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
    except Exception:
        size = 0
        mtime_str = ""

    rec: Dict[str, Any] = {
        "full_path": norm,
        "file_name": os.path.basename(norm),
        "ext": ext,
        "mime_type": mime,
        "size": size,
        "file_modified_at": mtime_str,
        "media_taken_at": "",
        "width": 0,
        "height": 0,
        "duration_sec": 0.0,
        "fast_hash": None,
        "thumbnail_blob": None,
        "is_offline": offline,
    }
    if offline and skip_hash_if_offline:
        return rec

    try:
        rec["fast_hash"] = compute_fast_hash(norm)
    except Exception:
        pass

    if mime == "image":
        rec.update(_extract_image_info(norm))
    elif mime == "video":
        rec.update(_extract_video_info(norm))
    return rec


class KBIntakeWorker(QThread):
    """Фоновая индексация перетащенных файлов/папок для режима разбора."""

    progress = pyqtSignal(int, int)
    finished_items = pyqtSignal(list, int)  # items, skipped_offline_count

    def __init__(self, paths: List[str], parent=None):
        super().__init__(parent)
        self.paths = list(paths)

    def run(self) -> None:
        files: List[str] = []
        for p in self.paths:
            if self.isInterruptionRequested():
                break
            if not safe_path_exists(p):
                continue
            if os.path.isdir(ensure_long_path(p)):
                for root, _, names in os.walk(ensure_long_path(p)):
                    if self.isInterruptionRequested():
                        break
                    for n in names:
                        files.append(os.path.join(root, n))
            else:
                files.append(p)

        results: List[Dict[str, Any]] = []
        offline_cnt = 0
        total = len(files)
        for idx, fp in enumerate(files, 1):
            if self.isInterruptionRequested():
                break
            meta = extract_file_metadata(fp, skip_hash_if_offline=True)
            if meta.get("is_offline"):
                offline_cnt += 1
            results.append(meta)
            if idx % 10 == 0 or idx == total:
                self.progress.emit(idx, total)

        self.finished_items.emit(results, offline_cnt)


class KBRelinkScanWorker(QThread):
    """Проверка реального наличия файлов из БД на ПК и поиск кандидатов в `pc_roots`."""

    finished_scan = pyqtSignal(list, list, list)  # found_uuids, missing_uuids, relink_candidates

    def __init__(self, db_files: List[Dict[str, Any]], search_roots: List[str], parent=None):
        super().__init__(parent)
        self.db_files = db_files
        self.search_roots = search_roots

    def run(self) -> None:
        found: List[str] = []
        missing: List[str] = []
        missing_records: List[Dict[str, Any]] = []

        for f in self.db_files:
            if self.isInterruptionRequested():
                return
            fp = f.get("full_path", "")
            if fp and safe_path_exists(fp):
                found.append(f["uuid"])
            else:
                missing.append(f["uuid"])
                missing_records.append(f)

        candidates: List[Dict[str, Any]] = []
        if missing_records and self.search_roots:
            need_sizes = {int(m.get("size", -1)) for m in missing_records if m.get("size")}
            disk_by_size: Dict[int, List[str]] = {}
            for root in self.search_roots:
                if self.isInterruptionRequested() or not safe_path_exists(root):
                    continue
                for r_dir, _, names in os.walk(ensure_long_path(root)):
                    if self.isInterruptionRequested():
                        return
                    for n in names:
                        fp = os.path.join(r_dir, n)
                        try:
                            sz = int(os.path.getsize(ensure_long_path(fp)))
                            if sz in need_sizes:
                                disk_by_size.setdefault(sz, []).append(fp)
                        except Exception:
                            pass

            for m in missing_records:
                sz = int(m.get("size", 0) or 0)
                matches = disk_by_size.get(sz, [])
                for cand_path in matches:
                    if is_cloud_offline_file(cand_path):
                        candidates.append({"file": m, "candidate_path": cand_path, "reason": "Размер совпал (облачный)"})
                        break
                    if m.get("fast_hash"):
                        try:
                            if compute_fast_hash(cand_path) == m["fast_hash"]:
                                candidates.append({"file": m, "candidate_path": cand_path, "reason": "Хэш и размер совпали"})
                                break
                        except Exception:
                            pass
                    else:
                        candidates.append({"file": m, "candidate_path": cand_path, "reason": "Размер совпал"})
                        break

        self.finished_scan.emit(found, missing, candidates)


def extract_video_frame_bytes(path: str, max_size: Tuple[int, int] = (800, 800), quality: int = 88) -> Optional[bytes]:
    """Извлекает качественный кадр из локального видеофайла (ffmpeg с фолбэком на OpenCV)."""
    from utils_io import strip_long_path_prefix

    clean_path = strip_long_path_prefix(path)
    try:
        import subprocess
        from config import AppContext

        ffmpeg = AppContext.get_ffmpeg_path()
        if ffmpeg and safe_path_exists(clean_path):
            startupinfo = None
            if os.name == "nt":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            for seek in ("00:00:00.500", "00:00:00"):
                cmd = [
                    ffmpeg, "-y", "-ss", seek, "-i", clean_path,
                    "-frames:v", "1", "-pix_fmt", "yuvj420p",
                    "-f", "image2pipe", "-vcodec", "mjpeg", "-",
                ]
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=startupinfo)
                try:
                    stdout, _ = proc.communicate(timeout=4)
                    if proc.returncode == 0 and stdout:
                        with Image.open(io.BytesIO(stdout)) as img:
                            thumb = img.copy()
                            thumb.thumbnail(max_size, Image.Resampling.LANCZOS)
                            if thumb.mode != "RGB":
                                thumb = thumb.convert("RGB")
                            buf = io.BytesIO()
                            thumb.save(buf, format="JPEG", quality=quality)
                            return buf.getvalue()
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
    except Exception:
        pass

    try:
        import cv2

        cap = cv2.VideoCapture(clean_path)
        if cap.isOpened():
            ret, frame = cap.read()
            cap.release()
            if ret and frame is not None:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                img = Image.fromarray(rgb)
                img.thumbnail(max_size, Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=quality)
                return buf.getvalue()
    except Exception:
        pass
    return None


class KBVideoFrameWorker(QThread):
    """Фоновое извлечение качественного кадра из видео для превью инспектора."""

    frame_ready = pyqtSignal(str, bytes)

    def __init__(self, fid: str, file_path: str, parent=None):
        super().__init__(parent)
        self.fid = fid
        self.file_path = file_path

    def run(self) -> None:
        if self.isInterruptionRequested() or not self.file_path or is_cloud_offline_file(self.file_path):
            return
        data = extract_video_frame_bytes(self.file_path, max_size=(800, 800), quality=88)
        if data and not self.isInterruptionRequested():
            self.frame_ready.emit(self.fid, data)
