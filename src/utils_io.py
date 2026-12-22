
import os
import shutil
import logging
import time


def ensure_long_path(path):
    r"""
    Ensure the path handles Windows long paths (prefix \\?\).
    """
    if not path:
        return path
    if os.name == 'nt' and path.startswith('\\\\?\\'):
        # Windows APIs strictly require backslashes when using the long path prefix
        return path.replace('/', '\\')
    if os.name == 'nt' and not path.startswith('\\\\?\\'):
        abs_path = os.path.abspath(path)
        if abs_path.startswith('\\\\'):
            # Это сетевой путь (UNC)
            return '\\\\?\\UNC\\' + abs_path[2:]
        return '\\\\?\\' + abs_path
    return path

def strip_long_path_prefix(path):
    if path and path.startswith('\\\\?\\'):
        return path[4:]
    return path

def safe_path_exists(path: str) -> bool:
    """Безопасная проверка существования пути (обход ограничения MAX_PATH на Windows)."""
    if not path: return False
    return os.path.exists(ensure_long_path(path))

def safe_is_file(path: str) -> bool:
    """Безопасная проверка, является ли путь файлом (обход ограничения MAX_PATH)."""
    if not path: return False
    return os.path.isfile(ensure_long_path(path))

def safe_is_dir(path: str) -> bool:
    """Безопасная проверка, является ли путь папкой (обход ограничения MAX_PATH)."""
    if not path: return False
    return os.path.isdir(ensure_long_path(path))

def smart_move_file(src, dst, progress_callback=None, stop_event=None):
    """
    Moves a file intelligently:
    1. Tries atomic os.rename() first (instant move within same filesystem).
    2. Falls back to chunked copy-delete if filesystems differ or rename fails.
    Supports a transparent Retry mechanism if the file is temporarily locked
    by a background media player or OS preview engine.
    
    Args:
        src (str): Source path.
        dst (str): Destination path.
        progress_callback (func): Function accepting (bytes_moved, total_bytes).
        stop_event (threading.Event): Event to check for cancellation.
        
    Returns:
        bool: True if successful, False if cancelled or failed.
    """
    if os.name == 'nt':
        src_abs = os.path.normpath(os.path.abspath(src))
        dst_abs = os.path.normpath(os.path.abspath(dst))
        
        # Используем префикс длинных путей только при реальной необходимости (длина пути >= 240 символов)
        if len(src_abs) >= 240 and not src_abs.startswith('\\\\?\\'):
            src = '\\\\?\\' + src_abs
        else:
            src = src_abs
            
        if len(dst_abs) >= 240 and not dst_abs.startswith('\\\\?\\'):
            dst = '\\\\?\\' + dst_abs
        else:
            dst = dst_abs

    CHUNK_SIZE = 1024 * 1024 # 1 MB
    MAX_RETRIES = 30
    RETRY_DELAY = 0.15 # 150 ms
    
    for attempt in range(MAX_RETRIES):
        if stop_event and stop_event.is_set():
            return False
            
        try:
            file_size = os.path.getsize(src)
            dst_dir = os.path.dirname(dst)
            
            # Ensure dir exists
            os.makedirs(dst_dir, exist_ok=True)
            
            # --- STRATEGY 1: ATOMIC RENAME (INSTANT) ---
            try:
                src_dev = os.stat(src).st_dev
                dst_dev = os.stat(dst_dir).st_dev
                
                if src_dev == dst_dev:
                    if stop_event and stop_event.is_set(): 
                        return False
                    
                    logging.debug(f"Same filesystem detected ({src_dev}). Attempting atomic rename for {src}")
                    os.rename(src, dst)
                    
                    # Report 100% progress immediately for UI stats consistency
                    if progress_callback:
                        progress_callback(file_size, file_size)
                    
                    logging.info("Atomic rename successful.")
                    return True
                    
            except OSError as e:
                # If file is locked, raise error to trigger Retry loop
                if isinstance(e, PermissionError) or (hasattr(e, 'winerror') and e.winerror == 32):
                    raise e
                # errno.EXDEV (18) = Cross-device link. This is expected if drives differ.
                logging.debug(f"Atomic rename not possible or failed (will try copy): {e}")
            except Exception as e:
                logging.warning(f"Unexpected error during atomic check: {e}")

            # --- STRATEGY 2: CHUNKED COPY (SLOW, SAFE, CANCELLABLE) ---
            logging.info("Starting chunked copy-delete sequence.")
            bytes_moved = 0
            
            # If file is locked, open() will raise PermissionError, triggering the Retry loop
            with open(src, 'rb') as fsrc, open(dst, 'wb') as fdst:
                while True:
                    if stop_event and stop_event.is_set():
                        logging.info("File move cancelled by user.")
                        break 
                    
                    chunk = fsrc.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    
                    fdst.write(chunk)
                    bytes_moved += len(chunk)
                    
                    if progress_callback:
                        progress_callback(bytes_moved, file_size)
            
            # Check cancellation again (outside loop)
            if stop_event and stop_event.is_set():
                if os.path.exists(dst):
                    try: os.remove(dst)
                    except Exception: pass
                return False
                
            # Copy metadata (timestamp, permissions)
            try:
                shutil.copystat(src, dst)
            except Exception as e:
                logging.warning(f"Failed to copy metadata: {e}")
            
            # Verify sizes match before deleting source
            if os.path.getsize(dst) == file_size:
                os.remove(src)
                return True
            else:
                logging.error("Size mismatch after copy. Source not deleted.")
                return False

        except (PermissionError, OSError) as e:
            # Check if this is a file lock error (WinError 32 or PermissionError)
            is_locked = isinstance(e, PermissionError) or (hasattr(e, 'winerror') and e.winerror == 32)
            if is_locked and attempt < MAX_RETRIES - 1:
                logging.warning(f"File locked: {src}. Retrying in {RETRY_DELAY}s (Attempt {attempt+1}/{MAX_RETRIES}). Error: {e}")
                # Remove partially copied destination file if it exists
                if os.path.exists(dst):
                    try: os.remove(dst)
                    except Exception: pass
                time.sleep(RETRY_DELAY)
                continue
                
            # Final failure on last attempt or other fatal IO error
            logging.error(f"Smart Move Final Failure ({src} -> {dst}): {e}")
            if os.path.exists(dst):
                try: os.remove(dst)
                except Exception: pass
            return False

    return False

def safe_cv2_imread(path: str):
    """
    Безопасное чтение изображения через OpenCV с поддержкой:
    1. Русских символов (кириллицы) в пути (через numpy.fromfile).
    2. Длинных путей Windows (через нормализацию и префикс \\?\).
    """
    import cv2
    import numpy as np
    
    path = ensure_long_path(os.path.normpath(path))
    try:
        # Чтение через байтовый поток numpy для обхода ограничений cv2.imread
        with open(path, "rb") as stream:
            bytes_array = bytearray(stream.read())
        numpyarray = np.asarray(bytes_array, dtype=np.uint8)
        img = cv2.imdecode(numpyarray, cv2.IMREAD_COLOR)
        
        # Если cv2 не справился (например, AVIF), пробуем через Pillow
        if img is None:
            try:
                from PIL import Image
                import pillow_avif
                with Image.open(path) as pil_img:
                    if pil_img.mode != 'RGB':
                        pil_img = pil_img.convert('RGB')
                    img = np.array(pil_img)
                    img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            except Exception as pil_e:
                logging.debug(f"Pillow fallback failed for {path}: {pil_e}")
                
        return img
    except Exception as e:
        logging.error(f"Ошибка безопасного чтения изображения {path}: {e}")
        return None

def safe_cv2_imwrite(path: str, img) -> bool:
    """
    Безопасная запись изображения через OpenCV с поддержкой кириллицы и длинных путей.
    """
    import cv2
    import numpy as np
    
    path = ensure_long_path(os.path.normpath(path))
    try:
        ext = os.path.splitext(path)[1].lower() or '.jpg'
        if ext == '.avif':
            from PIL import Image
            import pillow_avif
            rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(rgb_img)
            pil_img.save(path, format="AVIF")
            return True
            
        success, encoded_img = cv2.imencode(ext, img)
        if success:
            with open(path, "wb") as f:
                encoded_img.tofile(f)
            return True
        return False
    except Exception as e:
        logging.error(f"Ошибка безопасной записи изображения {path}: {e}")
        return False

def is_video_safe_for_qt(filepath: str) -> bool:
    """
    Проверяет видео на наличие экстремальных значений Sample Aspect Ratio (SAR), 
    которые приводят к падению QGraphicsVideoItem (ошибка swscaler invalid scaling dimension) 
    из-за переполнения 32-битного int при расчете разрешения внутри PyQt6.
    """
    if not filepath:
        return False
    try:
        import subprocess
        from logic_paths import get_ffprobe_exe
        ffprobe_exe = get_ffprobe_exe()
        if not os.path.exists(ffprobe_exe):
            return True # fallback if no ffprobe
            
        cmd = [ffprobe_exe, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=sample_aspect_ratio', '-of', 'default=noprint_wrappers=1:nokey=1', filepath]
        
        startupinfo = None
        if os.name == 'nt':
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, startupinfo=startupinfo)
        stdout, _ = proc.communicate(timeout=2)
        sar = stdout.strip()
        if sar and ':' in sar:
            num, den = sar.split(':')
            num, den = int(num), int(den)
            # If SAR values are larger than 10000, it's very suspicious and will likely cause integer overflow in Qt's swscaler
            if num > 10000 or den > 10000:
                logging.error(f"Блокировка видео с экстремальным SAR {sar} для защиты QMediaPlayer: {filepath}")
                return False
    except Exception as e:
        logging.debug(f"Ошибка проверки is_video_safe_for_qt для {filepath}: {e}")
    return True


def check_file_system_block(path: str) -> bool:
    """
    Проверяет, заблокирован ли файл системой Windows:
    1. Наличие скрытого потока безопасности NTFS Zone.Identifier (Mark of the Web).
    2. Наличие атрибута FILE_ATTRIBUTE_TEMPORARY (0x100), подавляющего создание превью проводником.
    """
    if not path:
        return False
    
    if os.name == 'nt':
        try:
            # 1. Проверка Zone.Identifier ADS
            zone_stream = ensure_long_path(path) + ":Zone.Identifier"
            if os.path.exists(zone_stream):
                return True
        except Exception:
            pass

        try:
            # 2. Проверка FILE_ATTRIBUTE_TEMPORARY
            import ctypes
            attrs = ctypes.windll.kernel32.GetFileAttributesW(ensure_long_path(path))
            if attrs != -1 and (attrs & 0x100):  # FILE_ATTRIBUTE_TEMPORARY
                return True
        except Exception:
            pass

    return False


def unblock_file_system_attributes(path: str) -> bool:
    """
    Безопасно снимает блокировки и временные атрибуты с файла:
    1. Удаляет поток NTFS Zone.Identifier (эквивалентно кнопке «Разблокировать» в свойствах файла).
    2. Сбрасывает флаг FILE_ATTRIBUTE_TEMPORARY.
    Возвращает True, если хотя бы один атрибут или поток был успешно очищен.
    """
    if not path or not os.path.exists(path):
        return False

    cleaned = False
    if os.name == 'nt':
        import ctypes
        # 1. Удаление потока Zone.Identifier
        try:
            zone_stream = ensure_long_path(path) + ":Zone.Identifier"
            if os.path.exists(zone_stream):
                if ctypes.windll.kernel32.DeleteFileW(zone_stream) or not os.path.exists(zone_stream):
                    cleaned = True
                else:
                    try:
                        os.remove(zone_stream)
                        cleaned = True
                    except Exception:
                        pass
        except Exception as e:
            logging.debug(f"[unblock_file_system_attributes] Ошибка удаления Zone.Identifier для {path}: {e}")

        # 2. Сброс FILE_ATTRIBUTE_TEMPORARY (0x100) и FILE_ATTRIBUTE_READONLY (0x1)
        try:
            long_path = ensure_long_path(path)
            attrs = ctypes.windll.kernel32.GetFileAttributesW(long_path)
            if attrs != -1 and (attrs & (0x100 | 0x1)):
                new_attrs = attrs & ~(0x100 | 0x1)
                if ctypes.windll.kernel32.SetFileAttributesW(long_path, new_attrs):
                    cleaned = True
        except Exception as e:
            logging.debug(f"[unblock_file_system_attributes] Ошибка сброса атрибутов для {path}: {e}")

    return cleaned


def is_dir_writable(dir_path: str) -> tuple[bool, str]:
    """Проверяет реальную возможность создания и удаления файла в директории."""
    import uuid

    if not dir_path:
        return False, "Путь к папке не задан."
    long_dir = ensure_long_path(os.path.normpath(dir_path))
    try:
        os.makedirs(long_dir, exist_ok=True)
        probe_path = os.path.join(long_dir, f".mk_write_test_{uuid.uuid4().hex[:8]}.tmp")
        with open(probe_path, "wb") as f:
            f.write(b"1")
        os.remove(probe_path)
        return True, ""
    except Exception as e:
        return False, str(e)

