
import os
import re
import shutil
import traceback
import sys
import time
import ctypes
import subprocess
import logging
from PyQt6.QtWidgets import QMessageBox, QApplication, QLabel, QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QFrame, QScrollArea, QWidget
from PyQt6.QtCore import QTimer, QUrl, Qt, QFile
from PyQt6.QtGui import QDesktopServices

from config import AppContext
from ui_dialogs_generic import ProgressDialog, SmartNameDialog, FileConflictDialog, FileDeletionConfirmDialog, BatchRenameErrorsDialog, MultiFileConflictDialog, MoveErrorsDialog, silent_warning
from .ui_sidebar_category import CategoryWidget
from .ui_sidebar_leaf import LeafNodeWidget
from .workers import ScanThread, MoveThread
from .logic_journal import MoveJournal
from .logic_automation import AutomationConfig, TemplateEngine
from .logic_mover import SorterMoverMixin
from utils_common import format_size, get_unique_filepath
from logic_cache import DirCache
from utils_io import smart_move_file, ensure_long_path, strip_long_path_prefix
from utils_extensions import VIDEO_EXTS, AUDIO_EXTS, IMAGE_EXTS

def safe_relpath(path: str, start: str) -> str:
    if not start:
        return strip_long_path_prefix(path)
    p = strip_long_path_prefix(path)
    s = strip_long_path_prefix(start)
    try:
        return os.path.relpath(p, s)
    except ValueError:
        return p

class FileOpsMixin(SorterMoverMixin):
    def _safe_close_dialog(self, dialog_attr_name):
        if not hasattr(self, dialog_attr_name): return
        dlg = getattr(self, dialog_attr_name)
        if dlg:
            try:
                dlg.setParent(None)
                if dlg.isVisible():
                    dlg.hide()
                    dlg.close()
                dlg.deleteLater()
            except RuntimeError: pass
            except Exception as e: logging.error(f"Error closing dialog: {e}")
            setattr(self, dialog_attr_name, None)

    def silent_sync_missing_files(self):
        """
        Тихо удаляет из очереди и сетки файлы, которые были удалены или перемещены в других модулях.
        Не перерисовывает всю сетку, а только скрывает несуществующие файлы, сохраняя фокус и прокрутку.
        """
        if not hasattr(self, '_raw_dir_files') or not self._raw_dir_files:
            return
            
        from utils_io import ensure_long_path
        long_unsort = ensure_long_path(self.UNSORT_DIR)
        missing_paths = []
        new_raw = []
        
        for f in self._raw_dir_files:
            full_path = ensure_long_path(os.path.join(long_unsort, f['rel_path']))
            if not os.path.exists(full_path):
                missing_paths.append(full_path)
            else:
                new_raw.append(f)
                
        if not missing_paths:
            return
            
        self._raw_dir_files = new_raw
        
        # Обновляем очередь
        new_queue = []
        new_current_index = 0
        found_next = False
        
        missing_rels = {safe_relpath(p, long_unsort) for p in missing_paths}
        
        for idx, rel_path in enumerate(self.files_queue):
            if rel_path in missing_rels:
                continue
            new_queue.append(rel_path)
            if not found_next and idx >= self.current_index:
                new_current_index = len(new_queue) - 1
                found_next = True
                
        if not found_next:
            new_current_index = len(new_queue) - 1 if new_queue else 0
        if new_current_index < 0:
            new_current_index = 0
            
        self.files_queue = new_queue
        self.current_index = new_current_index
        
        self.viewer.remove_files_from_view(missing_paths)
        self.viewer.sync_active_index(self.current_index, scroll=False)
        
        if getattr(self.viewer, 'current_view_mode', 0) == 0:
            self.show_current_file()
        else:
            self.on_selection_changed()

    def refresh_files_list(self, show_progress=True):
        """
        Scans Incoming folder to build the queue.
        show_progress: if True, shows the "Scanning..." dialog.
        """
        logging.info(f"Requesting file list refresh (show_progress={show_progress}).")
        
        if hasattr(self, 'scan_thread') and self.scan_thread and self.scan_thread.isRunning():
            logging.debug("Scan already in progress, skipping.")
            return

        if not self.UNSORT_DIR or not os.path.exists(self.UNSORT_DIR):
            if not getattr(self, 'virtual_folder_name', None):
                logging.warning(f"Scan path invalid: {self.UNSORT_DIR}")
                self.files_queue = []
                self._raw_dir_files = []
                if self.isVisible(): self.show_current_file()
                return
        else:
            # We are scanning a real folder, clear virtual session and thumbnail cache
            was_virtual = getattr(self, 'virtual_folder_name', None) is not None
            self.virtual_folder_name = None
            if hasattr(self, 'lbl_unsort_count'):
                self.lbl_unsort_count.virtual_getter = None
            from logic_paths import get_app_data_dir
            session_path = os.path.join(get_app_data_dir(), "virtual_session.json")
            if os.path.exists(session_path):
                try:
                    os.remove(session_path)
                except OSError as e:
                    logging.debug(f"Could not remove virtual session file {session_path}: {e}")
                
            from modules.sorter.thumbnail_loader import ThumbnailLoader
            ThumbnailLoader.inst().clear_cache()
            
            if was_virtual and hasattr(self, 'refresh_sidebar_styling'):
                self.refresh_sidebar_styling()

        if show_progress:
            logging.debug("Show scan dialog.")
            self.scan_dlg = ProgressDialog(AppContext.tr("scan_progress"), self, show_cancel=True)
            self.scan_dlg.setWindowModality(Qt.WindowModality.WindowModal)
            self.scan_dlg.cancelled.connect(self.cancel_scan)
            self.scan_dlg.show()
            QApplication.processEvents()
        
        recursive = self.config.get("scan_subfolders", False)
        
        if getattr(self, 'virtual_folder_name', None):
            # We are in virtual folder mode, validate which files still physically exist on disk
            logging.info("Validating and refreshing virtual folder files...")
            self._safe_close_dialog('scan_dlg')
            
            import json
            from logic_paths import get_app_data_dir
            from utils_io import safe_path_exists, ensure_long_path
            
            valid_files = []
            for f in getattr(self, '_raw_dir_files', []):
                p = f.get('rel_path', '')
                if p and safe_path_exists(p):
                    try:
                        stat = os.stat(ensure_long_path(p))
                        f['size'] = stat.st_size
                        f['mtime'] = stat.st_mtime
                        f['ctime'] = stat.st_ctime
                        valid_files.append(f)
                    except Exception:
                        pass
            
            self._raw_dir_files = valid_files
            session_path = os.path.join(get_app_data_dir(), "virtual_session.json")
            
            if valid_files:
                try:
                    with open(session_path, 'w', encoding='utf-8') as f_sess:
                        json.dump({"source_name": self.virtual_folder_name, "files": [f['rel_path'] for f in valid_files]}, f_sess, ensure_ascii=False)
                except Exception as e:
                    logging.warning(f"Failed to update virtual session: {e}")
                if hasattr(self, 'update_ui_for_virtual_folder'):
                    self.update_ui_for_virtual_folder()
                self.apply_local_filters_and_sorting(trigger_sync=True)
            else:
                # All files in virtual folder have been moved/deleted! Clean up virtual session
                logging.info("Virtual folder is empty after refresh. Exiting virtual folder mode.")
                if os.path.exists(session_path):
                    try: os.remove(session_path)
                    except Exception: pass
                self.virtual_folder_name = None
                if hasattr(self, 'lbl_unsort_count'):
                    self.lbl_unsort_count.virtual_getter = None
                self.update_paths_from_config()
                if hasattr(self, 'refresh_sidebar_styling'):
                    self.refresh_sidebar_styling()
                
                # If a real UNSORT_DIR is configured, scan it, otherwise show empty
                if self.UNSORT_DIR and os.path.exists(self.UNSORT_DIR):
                    self.refresh_files_list(show_progress=show_progress)
                else:
                    self.apply_local_filters_and_sorting(trigger_sync=True)
            return

        logging.info(f"Starting scan thread: {self.UNSORT_DIR}")
        # Передаем пустые расширения в ScanThread, чтобы он сканировал все файлы без дисковой фильтрации
        self.scan_thread = ScanThread(self.UNSORT_DIR, recursive, [], "include", parent=self)
        self.scan_thread.finished_scan.connect(self.on_scan_finished)
        self.scan_thread.start()

    def load_virtual_files(self, file_paths: list[str], source_name: str):
        """Loads an explicit list of absolute file paths (Virtual Folder)."""
        logging.info(f"Loading virtual folder from {source_name} with {len(file_paths)} files.")
        
        import json
        from logic_paths import get_app_data_dir
        session_path = os.path.join(get_app_data_dir(), "virtual_session.json")
        try:
            with open(session_path, 'w', encoding='utf-8') as f:
                json.dump({"source_name": source_name, "files": file_paths}, f, ensure_ascii=False)
        except Exception as e:
            logging.error(f"Failed to save virtual session: {e}")
            
        # Clean thumbnail cache for new virtual session
        from modules.sorter.thumbnail_loader import ThumbnailLoader
        ThumbnailLoader.inst().clear_cache()
        
        self.UNSORT_DIR = ""  # Empty string trick for absolute rel_paths
        self._raw_dir_files = []
        
        for p in file_paths:
            if not os.path.exists(p):
                continue
            try:
                stat = os.stat(p)
                self._raw_dir_files.append({
                    'rel_path': ensure_long_path(p),
                    'size': stat.st_size,
                    'mtime': stat.st_mtime,
                    'ctime': stat.st_ctime
                })
            except Exception:
                pass
                
        self.virtual_folder_name = source_name
        self.files_queue = []
        self.current_index = 0
        
        # Сбрасываем фильтры, чтобы переданные файлы не были случайно скрыты
        if hasattr(self, 'config') and isinstance(self.config, dict):
            self.config["filter_extensions"] = ""
            self.config["filter_min_size"] = 0.0
            self.config["filter_max_size"] = 0.0
            try:
                from .logic_config import ConfigManager
                ConfigManager.save(self.config)
            except ImportError:
                pass
        if hasattr(self, 'update_filter_ui'):
            self.update_filter_ui()
        
        # We must trigger UI refresh directly since there's no ScanThread
        self.apply_local_filters_and_sorting(trigger_sync=True)
        if hasattr(self, 'update_ui_for_virtual_folder'):
            self.update_ui_for_virtual_folder()
            
        # Ensure the view updates when the tab becomes visible
        self._incoming_dirty = True

    def _get_virtual_folder_text(self):
        if not getattr(self, 'virtual_folder_name', None): return None
        count = len(self._raw_dir_files) if hasattr(self, '_raw_dir_files') else 0
        total_size = sum(f.get('size', 0) for f in self._raw_dir_files) if hasattr(self, '_raw_dir_files') else 0
        from utils_common import format_size
        size_str = format_size(total_size)
        
        folder_display = self.virtual_folder_name
        if folder_display in ("Dropped Files", "Список файлов") and hasattr(AppContext, 'tr'):
            folder_display = AppContext.tr("virtual_folder_dropped")
            
        if AppContext.is_ru():
            if count % 10 == 1 and count % 100 != 11:
                f_word = "файл"
            elif 2 <= count % 10 <= 4 and (count % 100 < 10 or count % 100 >= 20):
                f_word = "файла"
            else:
                f_word = "файлов"
        else:
            f_word = "file" if count == 1 else "files"
            
        return f"{folder_display} ({count} {f_word}, {size_str})"

    def update_ui_for_virtual_folder(self):
        if not getattr(self, 'virtual_folder_name', None): return
        
        if hasattr(self, 'lbl_unsort_count'):
            self.lbl_unsort_count.virtual_getter = self._get_virtual_folder_text
            self.lbl_unsort_count.update_info()
            
        if hasattr(self, 'refresh_sidebar_styling'):
            self.refresh_sidebar_styling()

    def cancel_scan(self):
        logging.info("Сканирование входящей папки отменено пользователем.")
        if hasattr(self, 'scan_thread') and self.scan_thread:
            self.scan_thread.cancel()
            self._scan_was_cancelled = True
            self.scan_thread.wait()  # Гарантируем завершение потока до закрытия диалога
            self.scan_thread.deleteLater()
            self.scan_thread = None
        self._safe_close_dialog('scan_dlg')

    def on_scan_finished(self, files):
        import traceback
        try:
            if getattr(self, '_scan_was_cancelled', False):
                self._scan_was_cancelled = False
                self._safe_close_dialog('scan_dlg')
                if hasattr(self, 'scan_thread') and self.scan_thread:
                    self.scan_thread.deleteLater()
                self.scan_thread = None
                return

            if hasattr(self, 'scan_thread') and self.scan_thread and getattr(self.scan_thread, '_is_cancelled', False):
                logging.info("Результаты сканирования проигнорированы, так как оно было отменено.")
                self._safe_close_dialog('scan_dlg')
                if hasattr(self, 'scan_thread') and self.scan_thread:
                    self.scan_thread.deleteLater()
                self.scan_thread = None
                return

            current_set = set(f['rel_path'] for f in getattr(self, '_raw_dir_files', [])) if getattr(self, '_raw_dir_files', None) is not None else None
            new_set = set(f['rel_path'] for f in files)
            
            is_ui_dirty = getattr(self.viewer, 'is_loading_interrupted', False)
            
            if not is_ui_dirty and current_set is not None and current_set == new_set:
                logging.debug("Scan finished: No changes in file list, skipping UI refresh. Checking missing thumbnails...")
                self._safe_close_dialog('scan_dlg')
                if hasattr(self, 'scan_thread') and self.scan_thread:
                    self.scan_thread.deleteLater()
                self.scan_thread = None
                
                if self.viewer.current_view_mode != 0:
                    from PyQt6.QtCore import QSize
                    from modules.sorter.thumbnail_loader import ThumbnailLoader
                    loader = ThumbnailLoader.inst()
                    for f in files:
                        f_path = os.path.join(self.UNSORT_DIR, f['rel_path'])
                        norm_p = os.path.normpath(f_path)
                        if norm_p not in loader.cache:
                            ext = os.path.splitext(norm_p)[1].lower()
                            if ext in IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS:
                                loader.get_thumbnail(f_path, QSize(256, 256))
                return

            logging.info(f"Scan finished. Found {len(files)} files.")
            self._raw_dir_files = files
            self.apply_local_filters_and_sorting(trigger_sync=False)
            
            self._safe_close_dialog('scan_dlg')
            
            if self._pending_refresh_file:
                if self._pending_refresh_file in self.files_queue:
                    self.current_index = self.files_queue.index(self._pending_refresh_file)
                else:
                    if self.current_index >= len(self.files_queue): self.current_index = 0
                self._pending_refresh_file = None
            else:
                if self.current_index >= len(self.files_queue): self.current_index = 0
                
            should_reload_player = True
            if self.files_queue and self.current_file_path:
                new_file_rel = self.files_queue[self.current_index]
                new_file_full = os.path.join(self.UNSORT_DIR, new_file_rel)
                if os.path.normpath(new_file_full) == os.path.normpath(self.current_file_path):
                    should_reload_player = False

            self.viewer.sync_files_queue(self.UNSORT_DIR, self.files_queue, self.current_index)
        except Exception as e:
            logging.error(f"Exception in on_scan_finished: {e}", exc_info=True)
            raise

        if self.isVisible():
            if should_reload_player:
                self.show_current_file()
            else:
                if hasattr(self, 'update_file_info_label'):
                    self.update_file_info_label()
                if hasattr(self, 'video_controls'):
                    active = AppContext.session_video_speed_active if getattr(self, 'current_media_is_video', False) else AppContext.session_audio_speed_active
                    self.video_controls.update_speed_button(AppContext.session_fast_speed_val, active)
            
        self.lbl_unsort_count.update_info()
        self.lbl_todel_count.update_info()
        if hasattr(self, 'scan_thread') and self.scan_thread:
            self.scan_thread.deleteLater()
        self.scan_thread = None

    def apply_local_filters_and_sorting(self, trigger_sync=True):
        if not hasattr(self, '_raw_dir_files') or self._raw_dir_files is None:
            self._raw_dir_files = []
            
        raw_filter = self.config.get("filter_extensions", "")
        filter_mode = self.config.get("filter_mode", "include")
        
        valid_extensions = [e.strip().lower() for e in raw_filter.split(',') if e.strip()]
        normalized_extensions = []
        for ext in valid_extensions:
            if not ext.startswith('.'): ext = '.' + ext
            normalized_extensions.append(ext)
            
        # 1. Фильтрация
        filtered_files = []
        min_mb = self.config.get("filter_min_size", 0.0)
        max_mb = self.config.get("filter_max_size", 0.0)
        min_bytes = int(min_mb * 1024 * 1024) if min_mb > 0 else 0
        max_bytes = int(max_mb * 1024 * 1024) if max_mb > 0 else 0
        
        for f_info in self._raw_dir_files:
            size = f_info.get('size', 0)
            if min_bytes > 0 and size < min_bytes:
                continue
            if max_bytes > 0 and size > max_bytes:
                continue
                
            rel_path = f_info['rel_path']
            ext = os.path.splitext(rel_path)[1].lower()
            
            if normalized_extensions:
                if filter_mode == "include":
                    match = ext in normalized_extensions
                else: # exclude
                    match = ext not in normalized_extensions
            else:
                match = True
                
            if match:
                filtered_files.append(f_info)
                
        # 2. Сортировка
        sort_type = self.config.get("sort_type", "name_asc")
        
        if sort_type in ["name_asc", "name_desc"]:
            import re
            def natural_keys(text):
                return [int(c) if c.isdigit() else c.lower() for c in re.split('([0-9]+)', text)]
            reverse = sort_type == "name_desc"
            filtered_files.sort(key=lambda x: natural_keys(os.path.basename(x['rel_path'])), reverse=reverse)
        else:
            def get_sort_key(f_info):
                rel_path = f_info['rel_path']
                name = os.path.basename(rel_path).lower()
                ext = os.path.splitext(rel_path)[1].lower()
                
                if sort_type == "type_asc":
                    if ext in VIDEO_EXTS:
                        cat_order = 0
                    elif ext in IMAGE_EXTS:
                        cat_order = 1
                    elif ext in AUDIO_EXTS:
                        cat_order = 2
                    else:
                        cat_order = 3
                    return (cat_order, ext, name)
                elif sort_type == "size_desc" or sort_type == "size_asc":
                    return f_info.get('size', 0)
                elif sort_type == "mtime_desc" or sort_type == "mtime_asc":
                    return f_info.get('mtime', 0.0)
                elif sort_type == "ctime_desc" or sort_type == "ctime_asc":
                    return f_info.get('ctime', 0.0)
                else:
                    return name
            
            reverse = sort_type in ["size_desc", "mtime_desc", "ctime_desc"]
            filtered_files.sort(key=get_sort_key, reverse=reverse)
            
        self._all_filtered_files_queue = [f['rel_path'] for f in filtered_files]
        self._filtered_files_count = len(filtered_files)
        self._filtered_files_size = sum(f.get('size', 0) for f in filtered_files)
        
        # --- Pagination Slicing ---
        if not hasattr(self, 'page_index'):
            self.page_index = 0
            
        if hasattr(self, 'viewer') and self.viewer and self.viewer.current_view_mode == 0:
            total_items = len(self._all_filtered_files_queue)
            page_size = total_items if total_items > 0 else 1
        else:
            page_size = self.config.get("pagination_size", 1000)
            total_items = len(self._all_filtered_files_queue)
        
        total_pages = max(1, (total_items + page_size - 1) // page_size)
        if self.page_index >= total_pages:
            self.page_index = total_pages - 1
        if self.page_index < 0:
            self.page_index = 0
            
        start_idx = self.page_index * page_size
        end_idx = min(start_idx + page_size, total_items)
        
        new_queue = self._all_filtered_files_queue[start_idx:end_idx]
        self._current_page_count = len(new_queue)
        self._current_page_size = sum(f.get('size', 0) for f in filtered_files[start_idx:end_idx])
        
        # Update Viewer Pagination UI
        if hasattr(self, 'viewer') and self.viewer and hasattr(self.viewer, 'update_pagination_ui'):
            self.viewer.update_pagination_ui(self.page_index, total_pages)
        
        current_file = None
        if self.files_queue and self.current_index < len(self.files_queue):
            current_file = self.files_queue[self.current_index]
            
        self.files_queue = new_queue
        
        if current_file in self.files_queue:
            self.current_index = self.files_queue.index(current_file)
        else:
            self.current_index = 0
            
        if trigger_sync:
            self.viewer.sync_files_queue(self.UNSORT_DIR, self.files_queue, self.current_index)
            if self.isVisible():
                self.show_current_file()

    def change_page(self, delta):
        if not hasattr(self, '_all_filtered_files_queue'): return
        
        total_items = len(self._all_filtered_files_queue)
        if hasattr(self, 'viewer') and self.viewer and self.viewer.current_view_mode == 0:
            page_size = total_items if total_items > 0 else 1
        else:
            page_size = self.config.get("pagination_size", 1000)
        total_pages = max(1, (total_items + page_size - 1) // page_size)
        
        new_page = getattr(self, 'page_index', 0) + delta
        if new_page < 0:
            new_page = total_pages - 1
        elif new_page >= total_pages:
            new_page = 0
            
        if new_page != getattr(self, 'page_index', -1):
            self.page_index = new_page
            
            # Мгновенно обновляем текст счетчика страниц
            if hasattr(self, 'viewer') and self.viewer and hasattr(self.viewer, 'update_pagination_ui'):
                self.viewer.update_pagination_ui(self.page_index, total_pages)
                
            # Запускаем таймер с дебаунсом в 1 секунду перед загрузкой контента
            if not hasattr(self, '_pagination_timer'):
                from PyQt6.QtCore import QTimer
                self._pagination_timer = QTimer(self)
                self._pagination_timer.setSingleShot(True)
                self._pagination_timer.setInterval(1000)
                self._pagination_timer.timeout.connect(lambda: self.apply_local_filters_and_sorting(trigger_sync=True))
            
            self._pagination_timer.start()

    def refresh_pagination(self):
        # Clears disk thumbnail cache and triggers full refresh to reset state
        from modules.sorter.thumbnail_loader import ThumbnailLoader
        ThumbnailLoader.inst().clear_cache()
        self.manual_full_refresh(reset_position=False, silent=False)

    def apply_sorting_to_queue(self, sort_type, trigger_sync=True):
        self.config["sort_type"] = sort_type
        self.apply_local_filters_and_sorting(trigger_sync=trigger_sync)

    def open_sorter_settings_dialog(self):
        from .ui_dialog_settings import SorterSettingsDialog
        from .logic_config import ConfigManager
        
        old_recursive = self.config.get("scan_subfolders", False)
        
        dlg = SorterSettingsDialog(self.config, self)
        if dlg.exec():
            # Сохраняем измененные настройки
            ConfigManager.save(self.config)
            
            new_recursive = self.config.get("scan_subfolders", False)
            
            # Если изменился параметр рекурсивного сканирования, требуется полный переобход диска
            if self.isVisible():
                if new_recursive != old_recursive:
                    self.manual_full_refresh(reset_position=False, silent=True)
                else:
                    # Применяем новую сортировку и фильтры локально из ОЗУ
                    sort_type = self.config.get("sort_type", "name_asc")
                    self.apply_sorting_to_queue(sort_type, trigger_sync=True)
            else:
                if new_recursive != old_recursive:
                    self._settings_needs_full_refresh = True
                else:
                    self._settings_needs_sort_refresh = True

    def manual_full_refresh(self, reset_position=False, silent=False, target_path=None):
        if not silent:
            # Только при РУЧНОМ нажатии кнопки показываем визуальную индикацию
            self.btn_refresh.setText("")
            self.btn_refresh.setStyleSheet("QPushButton { background-color: #0f5132; border-radius: 5px; padding: 0px; }")
            QTimer.singleShot(2000, self.reset_refresh_button)
            
            # При ручном рефреше принудительно очищаем весь кэш статистики директорий
            DirCache.inst().clear()

        self.reload_categories_ui()
        
        if target_path:
             self._pending_refresh_file = target_path
        elif not reset_position and self.files_queue and self.current_index < len(self.files_queue):
            self._pending_refresh_file = self.files_queue[self.current_index]
        else: 
            self._pending_refresh_file = None
            if reset_position:
                self.current_index = 0

        # Вызываем сканирование файлов в Incoming (silent=silent подавит ProgressDialog)
        if hasattr(self, 'viewer') and self.viewer:
            self.viewer.is_loading_interrupted = True
        self.refresh_files_list(show_progress=not silent)

    def reset_refresh_button(self):
        self.btn_refresh.setText("")
        self.btn_refresh.setStyleSheet("QPushButton { background-color: #15803d; border-radius: 5px; padding: 0px; } QPushButton:hover { background-color: #166534; }")

    def _collect_watch_dirs(self, root, current_depth, max_depth, result_list, max_paths=100):
        if current_depth >= max_depth or len(result_list) >= max_paths:
            return
        try:
            with os.scandir(root) as it:
                for entry in it:
                    if len(result_list) >= max_paths:
                        break
                    if entry.name == ".mediakeeper":
                        continue
                    if entry.is_dir():
                        result_list.append(entry.path)
                        self._collect_watch_dirs(entry.path, current_depth + 1, max_depth, result_list, max_paths)
        except OSError as e:
            logging.debug(f"Could not scan watch directory {root}: {e}")

    def update_watcher_paths(self):
        if not self.fs_watcher: return
        existing = self.fs_watcher.directories()
        if existing: self.fs_watcher.removePaths(existing)
        
        paths_to_watch = []
        if self.UNSORT_DIR and os.path.exists(self.UNSORT_DIR): 
            paths_to_watch.append(self.UNSORT_DIR)
            
        max_depth = min(self.config.get("category_max_depth", 3), 2)  # Cap depth to 2 to prevent deep freezes
        max_total_paths = 150 # Max paths to watch to prevent addPaths freeze
        
        roots_to_check = []
        if self.SORT_DIR and os.path.exists(self.SORT_DIR):
            roots_to_check.append(self.SORT_DIR)
            
        if hasattr(self, 'temp_roots'):
            for t in self.temp_roots:
                if os.path.exists(t):
                    roots_to_check.append(t)
                
        for r in roots_to_check:
            if len(paths_to_watch) < max_total_paths:
                paths_to_watch.append(r)
                self._collect_watch_dirs(r, 0, max_depth, paths_to_watch, max_paths=max_total_paths)

        # Ensure we don't exceed the OS limit for QFileSystemWatcher
        paths_to_watch = list(set(paths_to_watch))[:max_total_paths]
        
        # Initialize subdirs cache for these paths to avoid false positive reloads
        known = getattr(self, '_known_subdirs_cache', {})
        for p in paths_to_watch:
            norm_p = os.path.normpath(p)
            if norm_p not in known and os.path.exists(norm_p):
                try:
                    current_subdirs = set()
                    for entry in os.scandir(norm_p):
                        if entry.is_dir() and entry.name != ".mediakeeper":
                            current_subdirs.add(entry.name)
                    known[norm_p] = current_subdirs
                except Exception:
                    pass
        self._known_subdirs_cache = known
        
        if paths_to_watch:
            try:
                self.fs_watcher.addPaths(paths_to_watch)
            except Exception as e:
                import logging
                logging.error(f"Error adding paths to watcher: {e}")

    def on_fs_directory_changed(self, path):
        # Если мы сами инициировали действие, игнорируем событие
        if getattr(self, '_ignore_watcher', False):
            logging.debug(f"Watcher: Ignoring event for {path} due to internal operation.")
            return
        if not hasattr(self, '_dirty_watcher_paths'):
            self._dirty_watcher_paths = set()
        self._dirty_watcher_paths.add(os.path.normpath(path))
        self.fs_debounce_timer.start()

    def on_fs_debounce_timeout(self):
        if getattr(self, '_ignore_watcher', False):
            # Откладываем обработку, пока идет внутренняя операция (перемещение и т.д.)
            self.fs_debounce_timer.start()
            return
            
        dirty = getattr(self, '_dirty_watcher_paths', set())
        self._dirty_watcher_paths = set()
        if not dirty:
            self.update_watcher_paths()
            return

        unsort_changed = False
        sort_changed = False
        
        norm_unsort = os.path.normpath(self.UNSORT_DIR) if self.UNSORT_DIR else None
        
        for p in dirty:
            norm_p = os.path.normpath(p)
            DirCache.inst().invalidate_with_parents(norm_p)
            if norm_unsort and norm_p == norm_unsort:
                unsort_changed = True
            else:
                # To prevent rebuilding the entire category tree on simple file moves,
                # we only trigger sort_changed if the subdirectories of the dirty path have changed.
                try:
                    if os.path.exists(norm_p):
                        current_subdirs = set()
                        for entry in os.scandir(norm_p):
                            if entry.is_dir() and entry.name != ".mediakeeper":
                                current_subdirs.add(entry.name)
                        
                        known = getattr(self, '_known_subdirs_cache', {})
                        if norm_p not in known or known[norm_p] != current_subdirs:
                            sort_changed = True
                            known[norm_p] = current_subdirs
                            self._known_subdirs_cache = known
                    else:
                        sort_changed = True # The watched directory itself was deleted
                except Exception:
                    sort_changed = True # Fallback if scandir fails

        if unsort_changed:
            logging.info("Watcher: Incoming directory changed. Quietly refreshing files list.")
            if self.isVisible():
                self.refresh_files_list(show_progress=False)
            else:
                self._incoming_dirty = True
            
        if sort_changed:
            logging.info("Watcher: Sort directory or category changed. Reloading categories UI.")
            if self.isVisible():
                self.reload_categories_ui()
            else:
                self._categories_dirty = True

        self.update_watcher_paths()

    def rename_current_file(self):
        if not self.current_file_path:
            silent_warning(self, "Info", AppContext.tr("msg_empty"))
            return
            
        long_current = ensure_long_path(self.current_file_path)
        if not os.path.exists(long_current):
            silent_warning(self, "Info", AppContext.tr("msg_empty"))
            return
            
        # Защита: переименование доступно только когда выбран строго 1 файл
        if self.viewer.stack.currentIndex() != 0:
            if len(self.viewer.get_selected_files()) != 1:
                return

        old_name = os.path.basename(self.current_file_path)
        parent_dir = os.path.dirname(self.current_file_path)
        
        dlg = SmartNameDialog("dlg_rename_title", "dlg_enter_name", parent_dir, old_name, self)
        if dlg.exec():
            new_name = dlg.final_name
            if new_name == old_name: return

            new_path = os.path.join(parent_dir, new_name)
            self._ignore_watcher = True
            self._stop_all_media_players()
            from PyQt6.QtCore import QThreadPool
            QThreadPool.globalInstance().waitForDone(1000)
            QApplication.processEvents() 
            try:
                # Блокируем watcher чтобы не вызывал рефреш дважды
                self._ignore_watcher = True
                
                long_new_path = ensure_long_path(new_path)
                os.rename(long_current, long_new_path)
                
                self.history.append([(new_path, self.current_file_path)])
                MoveJournal.inst().add_entry([(new_path, self.current_file_path)])
                
                long_unsort = ensure_long_path(self.UNSORT_DIR)
                rel_old = safe_relpath(long_current, long_unsort)
                rel_new = safe_relpath(long_new_path, long_unsort)
                if rel_old in self.files_queue:
                    idx = self.files_queue.index(rel_old)
                    self.files_queue[idx] = rel_new
                    self.current_index = idx
                
                # Обновляем RAM-кэш
                if hasattr(self, '_raw_dir_files') and self._raw_dir_files:
                    for f_info in self._raw_dir_files:
                        if os.path.normpath(f_info['rel_path']) == os.path.normpath(rel_old):
                            f_info['rel_path'] = rel_new
                            try:
                                stat = os.stat(long_new_path)
                                f_info['size'] = stat.st_size
                                f_info['mtime'] = stat.st_mtime
                                f_info['ctime'] = stat.st_ctime
                            except Exception:
                                pass
                            break

                old_path = self.current_file_path
                self.current_file_path = new_path
                if getattr(self.viewer, 'current_view_mode', 0) == 2:
                    self.lbl_filename.setText("")
                else:
                    self.lbl_filename.setText(new_name)
                
                self.viewer.update_file_path_in_view(old_path, new_path)
                if hasattr(self, 'viewer') and getattr(self.viewer, 'current_view_mode', -1) == 0:
                    self.show_current_file()
                else:
                    self.on_selection_changed()
            except Exception as e:
                logging.error(f"Rename error: {e}", exc_info=True)
                QMessageBox.critical(self, AppContext.tr("err_title"), f"{AppContext.tr('msg_rename_fail')} {e}")
                self.show_current_file() 
            finally:
                # Разблокируем watcher через короткое время
                QTimer.singleShot(500, lambda: setattr(self, '_ignore_watcher', False))
        self.setFocus()

    def on_affix_click(self, btn_type: str, payload: str, btn_widget: object = None) -> None:
        if getattr(self.viewer, 'current_view_mode', -1) == 0:
            # Одиночный режим просмотра
            if not self.current_file_path or not os.path.exists(self.current_file_path):
                return
            

            norm_path = os.path.normpath(strip_long_path_prefix(self.current_file_path))
            if hasattr(self, 'locked_files') and norm_path in self.locked_files:
                return

            selected = [self.current_file_path]
        else:
            # Режимы Grid/List (множественный выбор)
            selected = self.viewer.get_selected_files()
            if not selected:
                return
            if len(selected) > 40:
                return

        # ЗАЩИТА: Если перемещение/переименование уже идет, игнорируем
        if hasattr(self, 'move_thread') and self.move_thread and self.move_thread.isRunning():
            return

        template = payload
        errors = []
        simulated_counters = self.session_counters.copy()
        target_paths = {}
        new_paths_set = set()
        
        # Виртуальная симуляция (Dry Run)
        for old_path in selected:
            if not os.path.exists(old_path):
                errors.append(f"Файл не существует: {old_path}")
                continue
                
            current_dir = os.path.dirname(old_path)
            old_filename = os.path.basename(old_path)
            name_no_ext, ext = os.path.splitext(old_filename)
            
            current_seq_count = simulated_counters.get(template, 0) + 1
            simulated_counters[template] = current_seq_count
            
            if "%dell" in template:
                final_template = template
            else:
                mode = self.affix_window.get_mode()
                sep = self.config.get("affix_separator", "_")
                if mode == "prefix":
                    final_template = f"{template}{sep}%name"
                else:
                    final_template = f"%name{sep}{template}"
                    
            parent_name = os.path.basename(current_dir)
            clean_template = final_template
            match_dell = re.match(r'^%dell\[(.*)\]$', final_template)
            if match_dell:
                clean_template = match_dell.group(1)
            elif "%dell" in final_template:
                clean_template = final_template.replace("%dell", "")
                
            base_name = TemplateEngine.parse_template(clean_template, old_filename, parent_name, iterator=current_seq_count)
            
            # 1. Проверка на запрещенные символы в имени
            forbidden_chars = [c for c in r'\/:*?"<>|' if c in base_name]
            if forbidden_chars:
                forbidden_str = "".join(forbidden_chars)
                errors.append(f"Файл '{old_filename}': имя '{base_name}' содержит запрещенные символы: {forbidden_str}")
                continue
                
            # Целевой путь
            new_path = os.path.join(current_dir, base_name + ext)
            new_path_norm = os.path.normpath(new_path)
            old_path_norm = os.path.normpath(old_path)
            
            # 2. Проверка на дублирование в пакете
            if new_path_norm in new_paths_set:
                errors.append(f"Файл '{old_filename}': имя '{base_name + ext}' дублируется в пакете переименования")
                continue
                
            # 3. Проверка на существование файла на диске
            if new_path_norm != old_path_norm and os.path.exists(new_path):
                errors.append(f"Файл '{old_filename}': целевой файл уже существует: {os.path.basename(new_path)}")
                continue
                
            target_paths[old_path] = new_path
            new_paths_set.add(new_path_norm)

        # Вывод предупреждений
        if errors:
            if btn_widget and hasattr(self, 'animate_conflict_button'):
                self.animate_conflict_button(btn_widget)
                
            # Показываем красивый диалог со скроллируемым списком всех ошибок
            dlg = BatchRenameErrorsDialog(errors, self)
            dlg.exec()
            return

        any_changes = any(os.path.normpath(op) != os.path.normpath(np) for op, np in target_paths.items())
        if not any_changes:
            return

        # Физическое переименование
        if self.current_file_path and self.current_file_path in target_paths:
            self.media_player.stop()
            self.media_player.setSource(QUrl())
            self.viewer.clear_scene_content()
            QApplication.processEvents()

        self._ignore_watcher = True
        rename_pairs = []
        try:
            for old_path, new_path in target_paths.items():
                if os.path.normpath(old_path) == os.path.normpath(new_path):
                    continue
                os.rename(old_path, new_path)
                rename_pairs.append((new_path, old_path))
                
            # Сохраняем в историю одной операцией
            self.history.append(rename_pairs)
            MoveJournal.inst().add_entry(rename_pairs)
            self.session_counters = simulated_counters
            
            # Обновляем RAM-кэш и UI
            for new_path, old_path in rename_pairs:
                rel_old = safe_relpath(old_path, self.UNSORT_DIR)
                rel_new = safe_relpath(new_path, self.UNSORT_DIR)
                
                # Обновляем files_queue
                if rel_old in self.files_queue:
                    idx = self.files_queue.index(rel_old)
                    self.files_queue[idx] = rel_new
                    
                # Обновляем _raw_dir_files
                if hasattr(self, '_raw_dir_files') and self._raw_dir_files:
                    for f_info in self._raw_dir_files:
                        if os.path.normpath(f_info['rel_path']) == os.path.normpath(rel_old):
                            f_info['rel_path'] = rel_new
                            try:
                                stat = os.stat(new_path)
                                f_info['size'] = stat.st_size
                                f_info['mtime'] = stat.st_mtime
                                f_info['ctime'] = stat.st_ctime
                            except Exception:
                                pass
                            break
                            
                self.viewer.update_file_path_in_view(old_path, new_path)

            if self.current_file_path and self.current_file_path in target_paths:
                self.current_file_path = target_paths[self.current_file_path]
                if getattr(self.viewer, 'current_view_mode', 0) == 2:
                    self.lbl_filename.setText("")
                else:
                    self.lbl_filename.setText(os.path.basename(self.current_file_path))
                
            if getattr(self.viewer, 'current_view_mode', -1) == 0:
                self.show_current_file()
            else:
                self.on_selection_changed()
                
        except Exception as e:
            logging.error(f"Affix batch rename error: {e}", exc_info=True)
            # Откат в случае частичной ошибки на диске
            for np, op in reversed(rename_pairs):
                try:
                    os.rename(np, op)
                except Exception:
                    pass
            QMessageBox.critical(self, AppContext.tr("err_title"), f"{AppContext.tr('msg_rename_affix_err')} {e}")
            if getattr(self.viewer, 'current_view_mode', -1) == 0:
                self.show_current_file()
        finally:
            QTimer.singleShot(1000, lambda: setattr(self, '_ignore_watcher', False))

    def create_category(self):
        if not self.SORT_DIR or not os.path.exists(self.SORT_DIR): 
            logging.error("Root sort dir missing.")
            return

        dlg = SmartNameDialog("dlg_new_cat_title", "dlg_enter_name", self.SORT_DIR, "", self)
        if dlg.exec() and dlg.final_name:
            path = os.path.join(self.SORT_DIR, dlg.final_name)
            try:
                self._ignore_watcher = True
                os.makedirs(path, exist_ok=True)
                self.reload_categories_ui()
                self.update_watcher_paths() 
            except Exception as e:
                QMessageBox.critical(self, AppContext.tr("err_title"), f"{AppContext.tr('msg_create_cat_fail')} {e}")
            finally:
                QTimer.singleShot(1000, lambda: setattr(self, '_ignore_watcher', False))
        self.setFocus()

    def reload_categories_ui(self):
        pass

    def update_sort_order(self, parent_path, filename, new_index):
        try:
            norm_parent = os.path.normpath(parent_path)
            items = []
            
            if norm_parent in self.custom_orders: 
                items = self.custom_orders[norm_parent]
            else:
                try: 
                    items = [d for d in os.listdir(parent_path) if os.path.isdir(os.path.join(parent_path, d))]
                    items = sorted(items)
                except OSError as e:
                    logging.debug(f"Could not list directories in {parent_path}: {e}")
                    items = []
            
            if filename in items: items.remove(filename)
            if new_index < 0: new_index = 0
            if new_index > len(items): new_index = len(items)
            items.insert(new_index, filename)
            self.custom_orders[norm_parent] = items
            self.reload_categories_ui()
        except Exception as e:
            logging.error(f"Sort order update error: {e}", exc_info=True)



        # ЗАЩИТА: Если перемещение/переименование уже идет, игнорируем
        if hasattr(self, 'move_thread') and self.move_thread and self.move_thread.isRunning():
            return

        template = payload
        errors = []
        simulated_counters = self.session_counters.copy()
        target_paths = {}
        new_paths_set = set()
        
        # Виртуальная симуляция (Dry Run)
        for old_path in selected:
            if not os.path.exists(old_path):
                errors.append(f"Файл не существует: {old_path}")
                continue
                
            current_dir = os.path.dirname(old_path)
            old_filename = os.path.basename(old_path)
            name_no_ext, ext = os.path.splitext(old_filename)
            
            current_seq_count = simulated_counters.get(template, 0) + 1
            simulated_counters[template] = current_seq_count
            
            if "%dell" in template:
                final_template = template
            else:
                mode = self.affix_window.get_mode()
                sep = self.config.get("affix_separator", "_")
                if mode == "prefix":
                    final_template = f"{template}{sep}%name"
                else:
                    final_template = f"%name{sep}{template}"
                    
            parent_name = os.path.basename(current_dir)
            clean_template = final_template
            match_dell = re.match(r'^%dell\[(.*)\]$', final_template)
            if match_dell:
                clean_template = match_dell.group(1)
            elif "%dell" in final_template:
                clean_template = final_template.replace("%dell", "")
                
            base_name = TemplateEngine.parse_template(clean_template, old_filename, parent_name, iterator=current_seq_count)
            
            # 1. Проверка на запрещенные символы в имени
            forbidden_chars = [c for c in r'\/:*?"<>|' if c in base_name]
            if forbidden_chars:
                forbidden_str = "".join(forbidden_chars)
                errors.append(f"Файл '{old_filename}': имя '{base_name}' содержит запрещенные символы: {forbidden_str}")
                continue
                
            # Целевой путь
            new_path = os.path.join(current_dir, base_name + ext)
            new_path_norm = os.path.normpath(new_path)
            old_path_norm = os.path.normpath(old_path)
            
            # 2. Проверка на дублирование в пакете
            if new_path_norm in new_paths_set:
                errors.append(f"Файл '{old_filename}': имя '{base_name + ext}' дублируется в пакете переименования")
                continue
                
            # 3. Проверка на существование файла на диске
            if new_path_norm != old_path_norm and os.path.exists(new_path):
                errors.append(f"Файл '{old_filename}': целевой файл уже существует: {os.path.basename(new_path)}")
                continue
                
            target_paths[old_path] = new_path
            new_paths_set.add(new_path_norm)

        # Вывод предупреждений
        if errors:
            if btn_widget and hasattr(self, 'animate_conflict_button'):
                self.animate_conflict_button(btn_widget)
                
            # Показываем красивый диалог со скроллируемым списком всех ошибок
            dlg = BatchRenameErrorsDialog(errors, self)
            dlg.exec()
            return

        any_changes = any(os.path.normpath(op) != os.path.normpath(np) for op, np in target_paths.items())
        if not any_changes:
            return

        # Физическое переименование
        if self.current_file_path and self.current_file_path in target_paths:
            self.media_player.stop()
            self.media_player.setSource(QUrl())
            self.viewer.clear_scene_content()
            QApplication.processEvents()

        self._ignore_watcher = True
        rename_pairs = []
        try:
            for old_path, new_path in target_paths.items():
                if os.path.normpath(old_path) == os.path.normpath(new_path):
                    continue
                os.rename(old_path, new_path)
                rename_pairs.append((new_path, old_path))
                
            # Сохраняем в историю одной операцией
            self.history.append(rename_pairs)
            MoveJournal.inst().add_entry(rename_pairs)
            self.session_counters = simulated_counters
            
            # Обновляем RAM-кэш и UI
            for new_path, old_path in rename_pairs:
                rel_old = safe_relpath(old_path, self.UNSORT_DIR)
                rel_new = safe_relpath(new_path, self.UNSORT_DIR)
                
                # Обновляем files_queue
                if rel_old in self.files_queue:
                    idx = self.files_queue.index(rel_old)
                    self.files_queue[idx] = rel_new
                    
                # Обновляем _raw_dir_files
                if hasattr(self, '_raw_dir_files') and self._raw_dir_files:
                    for f_info in self._raw_dir_files:
                        if os.path.normpath(f_info['rel_path']) == os.path.normpath(rel_old):
                            f_info['rel_path'] = rel_new
                            try:
                                stat = os.stat(new_path)
                                f_info['size'] = stat.st_size
                                f_info['mtime'] = stat.st_mtime
                                f_info['ctime'] = stat.st_ctime
                            except Exception:
                                pass
                            break
                            
                self.viewer.update_file_path_in_view(old_path, new_path)

            if self.current_file_path and self.current_file_path in target_paths:
                self.current_file_path = target_paths[self.current_file_path]
                if getattr(self.viewer, 'current_view_mode', 0) == 2:
                    self.lbl_filename.setText("")
                else:
                    self.lbl_filename.setText(os.path.basename(self.current_file_path))
                
            if getattr(self.viewer, 'current_view_mode', -1) == 0:
                self.show_current_file()
            else:
                self.on_selection_changed()
                
        except Exception as e:
            logging.error(f"Affix batch rename error: {e}", exc_info=True)
            # Откат в случае частичной ошибки на диске
            for np, op in reversed(rename_pairs):
                try:
                    os.rename(np, op)
                except Exception:
                    pass
            QMessageBox.critical(self, AppContext.tr("err_title"), f"{AppContext.tr('msg_rename_affix_err')} {e}")
            if getattr(self.viewer, 'current_view_mode', -1) == 0:
                self.show_current_file()
        finally:
            QTimer.singleShot(1000, lambda: setattr(self, '_ignore_watcher', False))

    def create_category(self):
        if not self.SORT_DIR or not os.path.exists(self.SORT_DIR): 
            logging.error("Root sort dir missing.")
            return

        dlg = SmartNameDialog("dlg_new_cat_title", "dlg_enter_name", self.SORT_DIR, "", self)
        if dlg.exec() and dlg.final_name:
            path = os.path.join(self.SORT_DIR, dlg.final_name)
            try:
                self._ignore_watcher = True
                os.makedirs(path, exist_ok=True)
                self.reload_categories_ui()
                self.update_watcher_paths() 
            except Exception as e:
                QMessageBox.critical(self, AppContext.tr("err_title"), f"{AppContext.tr('msg_create_cat_fail')} {e}")
            finally:
                QTimer.singleShot(1000, lambda: setattr(self, '_ignore_watcher', False))
        self.setFocus()

    def reload_categories_ui(self):
        pass

    def update_sort_order(self, parent_path, filename, new_index):
        try:
            norm_parent = os.path.normpath(parent_path)
            items = []
            
            if norm_parent in self.custom_orders: 
                items = self.custom_orders[norm_parent]
            else:
                try:
                    items = sorted(os.listdir(parent_path))
                except OSError as e:
                    logging.debug(f"Could not list items in {parent_path}: {e}")
                    items = []
            
            if filename in items: items.remove(filename)
            if new_index < 0: new_index = 0
            if new_index > len(items): new_index = len(items)
            items.insert(new_index, filename)
            self.custom_orders[norm_parent] = items
            self.reload_categories_ui()
        except Exception as e:
            logging.error(f"Sort order update error: {e}", exc_info=True)



    def open_current_file_system(self):
        if self.current_file_path and os.path.exists(self.current_file_path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.current_file_path))

    def reveal_current_file_in_explorer(self):
        if self.current_file_path and os.path.exists(self.current_file_path):
            from utils_common import reveal_in_explorer
            reveal_in_explorer(self.current_file_path)
