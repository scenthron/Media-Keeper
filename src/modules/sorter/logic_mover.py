"""
logic_mover.py: Операции перемещения, удаления, отката (Undo) и остановки плееров для Сортировщика.
Выделено из logic_files.py для соблюдения порога размера модулей.
"""

import os
import shutil
import time
import ctypes
import subprocess
import logging
from PyQt6.QtWidgets import (
    QMessageBox, QApplication, QLabel, QDialog, QVBoxLayout, QHBoxLayout,
    QPushButton, QFrame, QScrollArea, QWidget
)
from PyQt6.QtCore import QTimer, QUrl, Qt, QFile

from config import AppContext
from ui_dialogs_generic import (
    ProgressDialog, FileConflictDialog, FileDeletionConfirmDialog,
    MultiFileConflictDialog, MoveErrorsDialog, silent_warning
)
from .workers import MoveThread
from .logic_journal import MoveJournal
from .logic_automation import AutomationConfig, TemplateEngine
from utils_common import format_size, get_unique_filepath
from logic_cache import DirCache
from utils_io import smart_move_file, ensure_long_path, strip_long_path_prefix
from utils_extensions import VIDEO_EXTS, AUDIO_EXTS, IMAGE_EXTS


def _safe_relpath(path: str, start: str) -> str:
    if not start:
        return strip_long_path_prefix(path)
    p = strip_long_path_prefix(path)
    s = strip_long_path_prefix(start)
    try:
        return os.path.relpath(p, s)
    except ValueError:
        return p


class SorterMoverMixin:
    def _stop_all_media_players(self, is_only_images=False, is_single_file=False):
        """Останавливает все плееры (основной, ховер, попапы) и освобождает хэндлы файлов."""
        import traceback
        try:
            # Если перемещаются только изображения, пропускаем долгое ожидание в QThreadPool и плеерах,
            # так как изображения не блокируются QMediaPlayer-ом на диске.
            if is_only_images:
                try:
                    if hasattr(self, '_recreate_main_player'):
                        self._recreate_main_player()
                    else:
                        self.media_player.stop()
                        self.media_player.setSource(QUrl())
                except Exception as e:
                    logging.debug(f"Exception stopping main player: {e}")
                try:
                    if hasattr(self, 'viewer') and self.viewer:
                        self.viewer.clear_scene_content()
                        if hasattr(self.viewer, 'grid_view') and self.viewer.grid_view:
                            try:
                                self.viewer.grid_view._stop_hover_playback(force=True)
                            except Exception as e:
                                logging.debug(f"Could not stop grid hover playback: {e}")
                        if hasattr(self.viewer, 'list_view') and self.viewer.list_view:
                            try:
                                self.viewer.list_view._stop_hover_playback(force=True)
                            except Exception as e:
                                logging.debug(f"Could not stop list hover playback: {e}")
                except Exception as e:
                    logging.debug(f"Exception clearing viewer/hover players: {e}")
                QApplication.processEvents()
                return
        except Exception as e:
            logging.error(f"Exception in _stop_all_media_players (part 1): {e}", exc_info=True)
            raise

        try:
            from PyQt6.QtCore import QThreadPool
            # Очищаем очередь, но не ждем завершения активных задач, если перемещается один файл
            QThreadPool.globalInstance().clear()
            if not is_single_file:
                QThreadPool.globalInstance().waitForDone(500)
        except Exception as e:
            logging.error(f"Error clearing QThreadPool: {e}")

        players_to_wait = []

        # Сначала собираем все плееры, которые могут держать файлы
        try:
            if hasattr(self, '_recreate_main_player'):
                self._recreate_main_player()
            else:
                self.media_player.stop()
                self.media_player.setSource(QUrl())
                players_to_wait.append(self.media_player)
        except Exception as e:
            logging.error(f"Error recreating main player: {e}")
            
        try:
            if hasattr(self, 'viewer') and self.viewer:
                for view_name in ['grid_view', 'list_view']:
                    view = getattr(self.viewer, view_name, None)
                    if view:
                        if hasattr(view, 'hover_player') and view.hover_player:
                            try:
                                view.hover_player.stop()
                                view.hover_player.setSource(QUrl())
                                view.hover_player.setVideoOutput(None)
                                players_to_wait.append(view.hover_player)
                            except Exception:
                                pass
                        
                        # Также берем плеер из попапа, если он открыт
                        if hasattr(view, 'large_preview_popup') and view.large_preview_popup:
                            try:
                                p_player = getattr(view.large_preview_popup, 'media_player', None)
                                if p_player:
                                    p_player.stop()
                                    p_player.setSource(QUrl())
                                    p_player.setVideoOutput(None)
                                    players_to_wait.append(p_player)
                                if hasattr(view.large_preview_popup, 'cleanup'):
                                    view.large_preview_popup.cleanup()
                                view.large_preview_popup.close()
                                view.large_preview_popup = None
                            except Exception:
                                pass
                                
                        # И для TableModeContainer (режим таблицы)
                        if hasattr(view, 'preview_widget') and view.preview_widget:
                            try:
                                if hasattr(view.preview_widget, 'stop_playback'):
                                    view.preview_widget.stop_playback(True)
                                t_player = getattr(view.preview_widget, 'player', None)
                                if t_player:
                                    t_player.stop()
                                    t_player.setSource(QUrl())
                                    players_to_wait.append(t_player)
                            except Exception:
                                pass
        except Exception as e:
            logging.error(f"Error gathering active hover players: {e}")

        # Теперь безопасно закрываем попапы и останавливаем ховер-воспроизведение
        try:
            if hasattr(self, 'viewer') and self.viewer:
                if hasattr(self.viewer, 'grid_view') and self.viewer.grid_view:
                    if hasattr(self.viewer.grid_view, '_stop_hover_playback'):
                        try:
                            self.viewer.grid_view._stop_hover_playback(force=True)
                        except Exception as e:
                            logging.debug(f"Could not stop grid hover playback: {e}")
                if hasattr(self.viewer, 'list_view') and self.viewer.list_view:
                    if hasattr(self.viewer.list_view, '_stop_hover_playback'):
                        try:
                            self.viewer.list_view._stop_hover_playback(force=True)
                        except Exception as e:
                            logging.debug(f"Could not stop list hover playback: {e}")
                self.viewer.clear_scene_content()
        except Exception as e:
            logging.error(f"Error stopping hover players: {e}")
            
        # Ждем, пока оставшиеся плееры перейдут в состояние NoMedia (высвободят файлы)
        if players_to_wait:
            try:
                import time
                from PyQt6.QtMultimedia import QMediaPlayer
                from PyQt6.QtCore import QCoreApplication
                start_t = time.time()
                while (time.time() - start_t) < 1.0:
                    all_no_media = True
                    for p in players_to_wait:
                        try:
                            if p.mediaStatus() != QMediaPlayer.MediaStatus.NoMedia:
                                all_no_media = False
                                break
                        except RuntimeError:
                            pass
                        except Exception:
                            pass
                    if all_no_media:
                        break
                    QCoreApplication.processEvents()
                    time.sleep(0.01)
            except Exception as e:
                logging.error(f"Error waiting for players NoMedia status: {e}")

        # Принудительно отрабатываем отложенное удаление QMediaPlayer/попапов и сборку мусора,
        # чтобы Windows Media Foundation немедленно закрыл файловые дескрипторы
        try:
            import gc
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()
            gc.collect()
        except Exception:
            pass

    def move_current_file(self, destination_dir, start_time=None):
        import time
        import traceback
        try:
            if start_time is None:
                start_time = time.perf_counter()
            logging.info(f"[PROFILER] Начало move_current_file. Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")

            if not destination_dir or not os.path.exists(destination_dir): 
                logging.error(f"Destination not found: {destination_dir}")
                return
                
            if hasattr(self, 'move_thread') and self.move_thread and self.move_thread.isRunning():
                logging.debug("Move already in progress, skipping.")
                return

            # Определяем список файлов для перемещения
            if self.viewer.current_view_mode == 0:
                selected_paths = [self.current_file_path] if self.current_file_path else []
            else:
                selected_paths = self.viewer.get_selected_files()

            # Если в режиме Grid/List выделенных файлов нет, но открыт быстрый просмотр, берем файл из быстрого просмотра
            if not selected_paths and self.viewer.current_view_mode in (1, 2):
                active_view = self.viewer.grid_view if self.viewer.current_view_mode == 1 else self.viewer.list_view
                if hasattr(active_view, 'large_preview_popup') and active_view.large_preview_popup:
                    popup = active_view.large_preview_popup
                    if hasattr(popup, 'filepath') and popup.filepath:
                        selected_paths = [popup.filepath]

            if not selected_paths:
                return

            if self.viewer.current_view_mode in (1, 2) and selected_paths:
                # Найдём максимальный индекс среди выделенных файлов, чтобы переместить фокус на файл после них
                max_idx = -1
                for p in selected_paths:
                    rel = _safe_relpath(p, getattr(self, 'UNSORT_DIR', ''))
                    norm_rel = strip_long_path_prefix(os.path.normpath(rel))
                    for idx, f in enumerate(getattr(self, 'files_queue', [])):
                        if strip_long_path_prefix(os.path.normpath(f)) == norm_rel:
                            if idx > max_idx:
                                max_idx = idx
                            break
                if max_idx >= 0:
                    self.current_index = max_idx

            # Проверяем, все ли перемещаемые файлы являются изображениями
            is_only_images = True
        except Exception as e:
            logging.error(f"Exception in move_current_file: {e}", exc_info=True)
            raise
        image_extensions = {'.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif', '.tiff', '.tif', '.heic', '.avif', '.apng', '.jfif'}
        for path in selected_paths:
            ext = os.path.splitext(path)[1].lower()
            if ext not in image_extensions:
                is_only_images = False
                break

        is_single_file = (len(selected_paths) == 1)

        # Отменяем фоновую генерацию миниатюр, чтобы освободить блокировку файлов ffmpeg
        try:
            from modules.sorter.thumbnail_loader import ThumbnailLoader
            loader = ThumbnailLoader.inst()
            for p in selected_paths:
                loader.cancel_for_file(p)
        except Exception as e:
            logging.debug(f"Failed to cancel thumbnail generation: {e}")

        self._ignore_watcher = True
        self._stop_all_media_players(is_only_images=is_only_images, is_single_file=is_single_file)

        pairs = []
        conflicts = []

        automation_cfg = AutomationConfig.load_config(destination_dir)

        for path in selected_paths:
            if not os.path.exists(path):
                continue
            original_filename = os.path.basename(path)
            name_no_ext, ext = os.path.splitext(original_filename)
            
            if automation_cfg and automation_cfg["enabled"]:
                template = automation_cfg["template"]
                collision = automation_cfg["collision"]
                try:
                    final_dest_path = TemplateEngine.get_unique_target(
                        destination_dir, template, original_filename, ext, collision
                    )
                except Exception as e:
                    logging.error(f"Automation Error: {e}", exc_info=True)
                    final_dest_path = os.path.join(destination_dir, original_filename)
            else:
                final_dest_path = os.path.join(destination_dir, original_filename)
                
            if os.path.exists(final_dest_path) and os.path.normpath(final_dest_path) != os.path.normpath(path):
                conflicts.append((path, final_dest_path))
            else:
                pairs.append((path, final_dest_path))

        # Разрешение конфликтов имен
        if conflicts:
            if len(selected_paths) == 1:
                # Для одного файла просто добавляем инкремент без показа диалога
                src, dst = conflicts[0]
                unique_dst = get_unique_filepath(os.path.dirname(dst), os.path.basename(src))
                if unique_dst:
                    pairs.append((src, unique_dst))
            else:
                # Для группы файлов показываем наш новый красивый диалог в стиле окна удаления
                dlg = MultiFileConflictDialog(conflicts, self)
                if dlg.exec():
                    if dlg.result_action == "rename":
                        for src, dst in conflicts:
                            unique_dst = get_unique_filepath(os.path.dirname(dst), os.path.basename(src))
                            if unique_dst:
                                pairs.append((src, unique_dst))
                    elif dlg.result_action == "skip":
                        pass
                    else:
                        self.show_current_file()
                        self.setFocus()
                        return
                else:
                    self.show_current_file()
                    self.setFocus()
                    return

        if not pairs:
            self.show_current_file()
            self.setFocus()
            return
        
        # Рассчитываем общий размер файлов
        total_size = 0
        for src, dst in pairs:
            try:
                if os.path.exists(src):
                    total_size += os.path.getsize(src)
            except OSError as e:
                logging.debug(f"Could not read size of {src}: {e}")

        self.move_dlg = ProgressDialog("Подготовка к перемещению...", self)
        self.move_dlg.setup_for_transfer(len(pairs))

        # Показываем диалог сразу, если файлов > 1 или размер > 50 МБ
        if len(pairs) > 1 or total_size > 52428800:
            self.move_dlg.show()
            self.move_progress_timer = None
        else:
            self.move_progress_timer = QTimer()
            self.move_progress_timer.setSingleShot(True)
            self.move_progress_timer.setInterval(5000)
            self.move_progress_timer.timeout.connect(self.move_dlg.show)
            self.move_progress_timer.start()
        
        # Блокируем watcher перед запуском потока
        self._ignore_watcher = True
        
        # Запоминаем список перемещаемых файлов, чтобы блокировать предпросмотр

        if not hasattr(self, 'locked_files'):
            self.locked_files = set()
        self.locked_files.update(os.path.normpath(strip_long_path_prefix(src)) for src, dst in pairs)
        
        self.move_thread = MoveThread(pairs, start_time=start_time, parent=self)
        self.move_thread.progress_update.connect(self.on_move_progress)
        self.move_thread.detailed_progress.connect(self.on_move_detailed_progress)
        self.move_thread.finished_move.connect(self.on_move_finished)
        logging.info(f"[PROFILER] Запуск MoveThread. Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")
        self.move_thread.start()

    def on_move_progress(self, current_idx, total, filename):
        if hasattr(self, 'move_dlg') and self.move_dlg:
            self.move_dlg.set_current_file(current_idx, filename)

    def on_move_detailed_progress(self, current_bytes, total_bytes, overall_bytes, overall_total_bytes):
        if hasattr(self, 'move_dlg') and self.move_dlg:
            self.move_dlg.update_bars(current_bytes, total_bytes, overall_bytes, overall_total_bytes)

    def on_move_finished(self, success, error_msg, succeeded_pairs, failed_pairs=None):
        import time
        start_time = getattr(self.move_thread, 'start_time', None)
        if start_time is None:
            start_time = time.perf_counter()
        logging.info(f"[PROFILER] on_move_finished запущен. Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")

        # Очищаем заблокированные файлы
        if hasattr(self, 'locked_files'):
            self.locked_files.clear()

        try:
            if hasattr(self, 'move_progress_timer') and self.move_progress_timer and self.move_progress_timer.isActive():
                self.move_progress_timer.stop()
            
            self._safe_close_dialog('move_dlg')
                
            if succeeded_pairs:
                history_entry = []
                for src, dst in succeeded_pairs:
                    src_dir = os.path.dirname(src)
                    dest_dir = os.path.dirname(dst)
                    file_size = 0
                    try:
                        file_size = os.path.getsize(dst)
                    except OSError as e:
                        logging.debug(f"Could not read size of {dst}: {e}")

                    # --- OPTIMISTIC UPDATE ---
                    DirCache.inst().optimistic_update(src_dir, -1, -file_size)
                    DirCache.inst().optimistic_update(dest_dir, 1, file_size)

                    history_entry.append((dst, src))

                self.history.append(history_entry)
                MoveJournal.inst().add_entry(history_entry)

                # Перестраиваем files_queue
                succeeded_src_rels = [_safe_relpath(src, self.UNSORT_DIR) for src, dst in succeeded_pairs]
                succeeded_src_rels_set = set(strip_long_path_prefix(os.path.normpath(r)) for r in succeeded_src_rels)
                
                # Удаляем перемещенные файлы из RAM-кэша
                if hasattr(self, '_raw_dir_files') and self._raw_dir_files:
                    self._raw_dir_files = [
                        f for f in self._raw_dir_files 
                        if strip_long_path_prefix(os.path.normpath(f['rel_path'])) not in succeeded_src_rels_set
                    ]
                
                new_queue = []
                new_current_index = 0
                found_next = False
                
                for idx, rel_path in enumerate(self.files_queue):
                    norm_rel = strip_long_path_prefix(os.path.normpath(rel_path))
                    if norm_rel in succeeded_src_rels_set:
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
                
                if not self.files_queue and getattr(self, '_raw_dir_files', []):
                    self.apply_local_filters_and_sorting(trigger_sync=True)
                    return
                    
                logging.info(f"[PROFILER] Шаг 1: optimistic_update и files_queue завершены. Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")
                
                # Refresh Sidebar styling to apply highlighting
                self.refresh_sidebar_styling()
                logging.info(f"[PROFILER] Шаг 2: refresh_sidebar_styling завершен. Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")
                
                # Update top labels for folder count/size
                if hasattr(self, 'lbl_unsort_count'): self.lbl_unsort_count.update_info()
                if hasattr(self, 'lbl_todel_count'): self.lbl_todel_count.update_info()
                
                # Синхронизируем очередь в UI точечно без полной перерисовки
                succeeded_srcs = [src for src, dst in succeeded_pairs]
                self.viewer.remove_files_from_view(succeeded_srcs)
                logging.info(f"[PROFILER] Шаг 3: remove_files_from_view завершен (плитка скрыта). Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")
                
                self.viewer.sync_active_index(self.current_index, scroll=False)
                
                if getattr(self.viewer, 'current_view_mode', 0) == 0:
                    self.show_current_file()
                    logging.info(f"[PROFILER] Шаг 4: show_current_file (одиночный) завершен. Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")
                else:
                    self.on_selection_changed()
                    logging.info(f"[PROFILER] Шаг 4: on_selection_changed (плитки) завершен. Прошло времени: {(time.perf_counter() - start_time)*1000:.2f} ms")
            
            if not success:
                if failed_pairs:
                    # Показываем наше новое красивое окно ошибок перемещения в стиле окна удаления
                    dlg = MoveErrorsDialog(failed_pairs, self)
                    dlg.exec()
                else:
                    msg = error_msg if error_msg else AppContext.tr("msg_unknown_error")
                    QMessageBox.critical(self, AppContext.tr("err_title"), f"{AppContext.tr('msg_move_fail')}\n\n{msg}")
                if self.isVisible() and getattr(self.viewer, 'current_view_mode', 0) == 0:
                    self.show_current_file()
        except Exception as e:
            logging.error(f"Error handling finished move: {e}", exc_info=True)
            QMessageBox.critical(self, AppContext.tr("err_title"), f"Error post-processing move: {e}")
        finally:
            # Разблокируем watcher с задержкой
            QTimer.singleShot(1000, lambda: setattr(self, '_ignore_watcher', False))
            self.setFocus()

    def delete_file(self):
        path_to_trash = getattr(self, 'session_trash_path', None)
        if not path_to_trash:
             path_to_trash = self.TO_DEL_DIR

        if path_to_trash and os.path.exists(path_to_trash):
            self.move_current_file(path_to_trash)
        else:
             silent_warning(self, AppContext.tr("err_title"), AppContext.tr("msg_trash_not_set"))

    def delete_files_permanently(self, file_paths):
        if not file_paths:
            return

        try:
            confirm_dlg = FileDeletionConfirmDialog(file_paths, self.viewer if hasattr(self, 'viewer') else self)
            if confirm_dlg.exec() != QDialog.DialogCode.Accepted:
                return

            self._ignore_watcher = True
            self._stop_all_media_players()

            deleted_paths = []
            deleted_cache_updates = []
            for path in file_paths:
                long_p = ensure_long_path(path)
                if not os.path.exists(long_p):
                    continue
                try:
                    file_size = 0
                    if os.path.isfile(long_p):
                        file_size = os.path.getsize(long_p)
                        
                    success = QFile.moveToTrash(long_p)
                    # QFile.moveToTrash returns (bool, str) on Windows in PyQt6, or bool on other platforms
                    trash_ok = success[0] if isinstance(success, tuple) else bool(success)
                    if not trash_ok:
                        if os.path.isdir(long_p):
                            shutil.rmtree(long_p)
                        else:
                            os.remove(long_p)
                            
                    deleted_paths.append(path)
                    deleted_cache_updates.append((os.path.dirname(path), file_size))
                    logging.info(f"[Files] Файл удален: {path}")
                except Exception as e:
                    logging.error(f"[Files] Не удалось удалить файл '{path}': {e}", exc_info=True)
                    
            if not deleted_paths:
                return
                
            for parent_dir, file_size in deleted_cache_updates:
                from logic_cache import DirCache
                DirCache.inst().optimistic_update(parent_dir, -1, -file_size)
                
            norm_deleted_set = set(strip_long_path_prefix(os.path.normpath(p)) for p in deleted_paths)
            
            # Удаляем удаленные файлы из RAM-кэша (для обычной и виртуальной папки)
            if hasattr(self, '_raw_dir_files') and self._raw_dir_files:
                self._raw_dir_files = [
                    f for f in self._raw_dir_files
                    if strip_long_path_prefix(os.path.normpath(
                        os.path.join(self.UNSORT_DIR, f['rel_path']) if self.UNSORT_DIR else f['rel_path']
                    )) not in norm_deleted_set
                ]
            
            new_queue = []
            found_next = False
            new_current_index = self.current_index
            
            for idx, rel_path in enumerate(self.files_queue):
                full_path = strip_long_path_prefix(os.path.normpath(os.path.join(self.UNSORT_DIR, rel_path)))
                if full_path in norm_deleted_set:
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
            
            if not self.files_queue and getattr(self, '_raw_dir_files', []):
                self.apply_local_filters_and_sorting(trigger_sync=True)
                return
            
            # Update top labels for folder count/size
            if hasattr(self, 'lbl_unsort_count'): self.lbl_unsort_count.update_info()
            if hasattr(self, 'lbl_todel_count'): self.lbl_todel_count.update_info()
            
            # Обновляем UI
            self.viewer.remove_files_from_view(deleted_paths)
            self.viewer.sync_active_index(self.current_index, scroll=False)
            
            if hasattr(self, 'viewer') and getattr(self.viewer, 'current_view_mode', -1) == 0:
                self.show_current_file()
            else:
                self.on_selection_changed()
        except Exception as e:
            logging.error(f"Error during permanent deletion: {e}", exc_info=True)
            QMessageBox.critical(self, AppContext.tr("err_title"), f"Error during deletion: {e}")

    def next_file(self):
        if self.files_queue:
            self.current_index = (self.current_index + 1) % len(self.files_queue)
            self.show_current_file()
        self.setFocus()

    def prev_file(self):
        if self.files_queue:
            self.current_index = (self.current_index - 1) % len(self.files_queue)
            self.show_current_file()
        self.setFocus()

    def move_up(self):
        if hasattr(self, 'viewer'):
            self.viewer.navigate_vertical(-1)
        self.setFocus()

    def move_down(self):
        if hasattr(self, 'viewer'):
            self.viewer.navigate_vertical(1)
        self.setFocus()

    def undo_action(self, journal_entry=None) -> None:
        if journal_entry:
            action = None
            pairs = [(p["dst"], p["src"]) for p in journal_entry.get("pairs", [])]
            self._pending_undo_entry = journal_entry
        else:
            if not self.history: return
            action = self.history.pop()
            
            if isinstance(action, tuple) and len(action) == 2 and isinstance(action[0], str):
                pairs = [action]
            else:
                pairs = action  # list of (dest_path, orig_path)
            self._pending_undo_entry = None
            
        if not pairs:
            return
            
        succeeded = []
        try:
            # Блокируем watcher
            self._ignore_watcher = True
            self._stop_all_media_players()
            from PyQt6.QtCore import QThreadPool
            QThreadPool.globalInstance().waitForDone(1000)
            QApplication.processEvents()

            resolved_pairs = []
            total_size = 0
            for current_loc, original_loc in reversed(pairs):
                long_curr = ensure_long_path(current_loc)
                long_orig = ensure_long_path(original_loc)
                if os.path.exists(long_curr):
                    os.makedirs(os.path.dirname(long_orig), exist_ok=True)
                    
                    if os.path.exists(long_orig):
                        base, ext = os.path.splitext(original_loc)
                        counter = 1
                        target_path = original_loc
                        long_target = ensure_long_path(target_path)
                        while os.path.exists(long_target):
                            target_path = f"{base}_undo_{counter}{ext}"
                            long_target = ensure_long_path(target_path)
                            counter += 1
                    else:
                        target_path = original_loc
                        long_target = long_orig
                    
                    file_size = os.path.getsize(long_curr)
                    resolved_pairs.append((long_curr, long_target))
                    total_size += file_size
                    
            if not resolved_pairs:
                self._ignore_watcher = False
                return
                
            self.undo_dlg = ProgressDialog("Отмена перемещения...", self)
            self.undo_dlg.setup_for_transfer(len(resolved_pairs))

            if len(resolved_pairs) > 1 or total_size > 52428800:
                self.undo_dlg.show()
                self.undo_progress_timer = None
            else:
                self.undo_progress_timer = QTimer()
                self.undo_progress_timer.setSingleShot(True)
                self.undo_progress_timer.setInterval(5000)
                self.undo_progress_timer.timeout.connect(self.undo_dlg.show)
                self.undo_progress_timer.start()


            if not hasattr(self, 'locked_files'):
                self.locked_files = set()
            self.locked_files.update(os.path.normpath(strip_long_path_prefix(src)) for src, dst in resolved_pairs)

            import time
            self.undo_thread = MoveThread(resolved_pairs, start_time=time.perf_counter(), parent=self)
            self.undo_thread.progress_update.connect(lambda c, t, f: self.undo_dlg.set_current_file(c, f) if hasattr(self, 'undo_dlg') and self.undo_dlg else None)
            self.undo_thread.detailed_progress.connect(lambda c, t, o, ot: self.undo_dlg.update_bars(c, t, o, ot) if hasattr(self, 'undo_dlg') and self.undo_dlg else None)
            self.undo_thread.finished_move.connect(self.on_undo_finished)
            self.undo_thread.start()

        except Exception as e:
            logging.error(f"Undo setup error: {e}", exc_info=True)
            QMessageBox.critical(self, AppContext.tr("err_title"), AppContext.tr("msg_undo_fail") + f"\n{e}")
            if action:
                self.history.append(action)
            QTimer.singleShot(1000, lambda: setattr(self, '_ignore_watcher', False))

    def on_undo_finished(self, success, error_msg, succeeded_pairs, failed_pairs=None):
        if hasattr(self, 'locked_files'):
            self.locked_files.clear()
            
        try:
            if getattr(self, '_pending_undo_entry', None) and succeeded_pairs:
                MoveJournal.inst().mark_done(self._pending_undo_entry["id"])
                self._pending_undo_entry = None
                
            if hasattr(self, 'undo_progress_timer') and self.undo_progress_timer and self.undo_progress_timer.isActive():
                self.undo_progress_timer.stop()
            self._safe_close_dialog('undo_dlg')
            
            succeeded = []
            for src, dst in succeeded_pairs:
                try:
                    file_size = os.path.getsize(ensure_long_path(dst))
                except OSError as e:
                    logging.debug(f"Could not read size of {dst}: {e}")
                    file_size = 0
                succeeded.append((src, dst, file_size))
                
            if succeeded:
                # Обновляем кэш статистики
                for current_loc, target_path, file_size in succeeded:
                    src_dir = os.path.dirname(current_loc)
                    dest_dir = os.path.dirname(target_path)
                    DirCache.inst().optimistic_update(src_dir, -1, -file_size)
                    DirCache.inst().optimistic_update(dest_dir, 1, file_size)

                # Удаляем старые переименованные пути из RAM-кэша и UI
                current_locs_to_remove = []
                for current_loc, target_path, file_size in succeeded:
                    try:
                        long_curr = ensure_long_path(current_loc)
                        long_unsort = ensure_long_path(self.UNSORT_DIR)
                        rel_current = _safe_relpath(long_curr, long_unsort)
                        if not rel_current.startswith('..') and not os.path.isabs(rel_current):
                            current_locs_to_remove.append(current_loc)
                    except Exception:
                        pass
                
                if current_locs_to_remove:
                    self.viewer.remove_files_from_view(current_locs_to_remove)
                    if hasattr(self, '_raw_dir_files') and self._raw_dir_files:
                        long_unsort = ensure_long_path(self.UNSORT_DIR)
                        norm_removes = {os.path.normpath(_safe_relpath(p, long_unsort)) for p in current_locs_to_remove}
                        self._raw_dir_files = [f for f in self._raw_dir_files if os.path.normpath(f['rel_path']) not in norm_removes]

                if not hasattr(self, '_raw_dir_files') or self._raw_dir_files is None:
                    self._raw_dir_files = []
                
                # Добавляем в RAM-кэш восстановленные файлы
                existing_rels = {os.path.normpath(f['rel_path']) for f in self._raw_dir_files}
                for current_loc, target_path, file_size in succeeded:
                    long_target = ensure_long_path(target_path)
                    long_unsort = ensure_long_path(self.UNSORT_DIR)
                    rel_path = _safe_relpath(long_target, long_unsort)
                    norm_rel = os.path.normpath(rel_path)
                    if norm_rel not in existing_rels:
                        try:
                            stat = os.stat(long_target)
                            mtime = stat.st_mtime
                            ctime = stat.st_ctime
                        except Exception:
                            mtime = 0.0
                            ctime = 0.0
                        self._raw_dir_files.append({
                            'rel_path': rel_path,
                            'size': file_size,
                            'mtime': mtime,
                            'ctime': ctime
                        })
                
                # Применяем фильтры и сортировку в памяти без перерисовки UI
                self.apply_local_filters_and_sorting(trigger_sync=False)
                
                # Обновляем структуру дерева в сайдбаре, чтобы счетчики категорий были точными
                # self.reload_categories_ui() - отключено, чтобы дерево не моргало и не перерисовывалось полностью
                self.refresh_sidebar_styling()
                
                # Синхронизируем UI с учетом группировки
                main_app = self.viewer.get_main_app()
                group_enabled = main_app.config.get("group_by_sort", False) if main_app and hasattr(main_app, 'config') else False
                
                first_target_rel = _safe_relpath(succeeded[0][1], self.UNSORT_DIR)
                if first_target_rel in self.files_queue:
                    self.current_index = self.files_queue.index(first_target_rel)
                else:
                    self.current_index = 0
                
                if group_enabled:
                    self.viewer.sync_files_queue(self.UNSORT_DIR, self.files_queue, self.current_index, silent=True)
                    if getattr(self.viewer, 'current_view_mode', -1) == 0:
                        self.show_current_file()
                    else:
                        self.on_selection_changed()
                else:
                    files_to_insert = []
                    for current_loc, target_path, file_size in succeeded:
                        rel_path = _safe_relpath(target_path, self.UNSORT_DIR)
                        if rel_path in self.files_queue:
                            idx = self.files_queue.index(rel_path)
                            files_to_insert.append((target_path, idx))
                            
                    if files_to_insert:
                        files_to_insert.sort(key=lambda x: x[1])
                        self.viewer.insert_files_into_view(files_to_insert)
                        self.viewer.sync_active_index(self.current_index, scroll=False)
                        if getattr(self.viewer, 'current_view_mode', -1) == 0:
                            self.show_current_file()
                        else:
                            self.on_selection_changed()
                
            if not success:
                logging.error(f"Undo thread error: {error_msg}")
                if failed_pairs:
                    from ui_dialogs_generic import MoveErrorsDialog
                    err_dlg = MoveErrorsDialog(failed_pairs, self)
                    err_dlg.exec()
        finally:
            QTimer.singleShot(1000, lambda: setattr(self, '_ignore_watcher', False))
            
        self.setFocus()

