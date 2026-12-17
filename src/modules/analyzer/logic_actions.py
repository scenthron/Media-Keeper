"""
logic_actions.py: Действия с файлами (выделение, удаление, перемещение, подсветка при наведении
и переходы в Cleaner/Sorter) для AnalyzerWidget.
Выделено из ui_main.py для соблюдения порога размера модулей.
"""

import os
import shutil
import logging
from PyQt6.QtWidgets import QMessageBox, QFileDialog, QPushButton, QApplication
from PyQt6.QtCore import Qt

from config import AppContext
from utils_common import format_size
from utils_io import ensure_long_path, safe_path_exists, smart_move_file


class AnalyzerActionsMixin:
    def silent_confirm(self, title, msg):
        """Silent confirmation box without Windows sounds."""
        mb = QMessageBox(self)
        mb.setWindowTitle(title)
        mb.setText(msg)
        mb.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        mb.setDefaultButton(QMessageBox.StandardButton.No)
        # Avoid setIcon to prevent sounds. We could use iconPixmap if needed.
        return mb.exec() == QMessageBox.StandardButton.Yes

    def silent_info(self, title, msg):
        """Silent information box without Windows sounds."""
        mb = QMessageBox(self)
        mb.setWindowTitle(title)
        mb.setText(msg)
        mb.setStandardButtons(QMessageBox.StandardButton.Ok)
        mb.exec()

    def on_dest_path_changed(self, path):
        self.update_action_buttons()

    def on_select_all_clicked(self):
        self.detail_table.select_all(True)
        self.update_action_buttons()

    def on_select_none_clicked(self):
        self.detail_table.select_all(False)
        self.update_action_buttons()

    def update_action_buttons(self, *args):
        selected = self.detail_table.get_selected_files()
        has_selection = bool(selected)
        self.btn_delete_files.setEnabled(has_selection)
        self.btn_move_to.setEnabled(has_selection)
        dest_dir = self.drop_zone.get_path()
        self.btn_move_files.setEnabled(has_selection and bool(dest_dir))

    def browse_dest_folder(self):
        start_dir = AppContext.get_sort_dir()
        d = QFileDialog.getExistingDirectory(self, AppContext.tr("dlg_browse"), start_dir)
        if d: self.drop_zone.set_path(d)

    def handle_single_action(self, path, action):
        if action == 'delete':
            from PyQt6.QtWidgets import QDialog
            from ui_dialogs_generic import FileDeletionConfirmDialog
            dlg = FileDeletionConfirmDialog([path], self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                        self.remove_paths_from_memory([path])
                        msg = f"{AppContext.tr('anl_delete_success')}.\n\n{AppContext.tr('anl_rescan_recommended')}"
                        self.silent_info(AppContext.tr("anl_toolbar_title"), msg)
                except Exception as e:
                    logging.error(f"Failed to delete {path}: {e}")
                    self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_err_delete").format(e))
        elif action == 'move':
            dest_dir = self.drop_zone.get_path()
            if not dest_dir or not os.path.exists(dest_dir):
                self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_msg_select_dest"))
                return
            
            dest_path = self.get_safe_dest_path(dest_dir, path)
            try:
                if smart_move_file(path, dest_path):
                    self.remove_paths_from_memory([path])
                    msg = f"{AppContext.tr('anl_move_success')}.\n\n{AppContext.tr('anl_rescan_recommended')}"
                    self.silent_info(AppContext.tr("anl_toolbar_title"), msg)
                else:
                    shutil.move(path, dest_path)
                    self.remove_paths_from_memory([path])
                    msg = f"{AppContext.tr('anl_move_success')}.\n\n{AppContext.tr('anl_rescan_recommended')}"
                    self.silent_info(AppContext.tr("anl_toolbar_title"), msg)
            except Exception as e:
                logging.error(f"Failed to move {path}: {e}")
                self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_err_move").format(e))

    def on_delete_clicked(self):
        selected = self.detail_table.get_selected_files()
        if not selected:
            self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_msg_no_selection"))
            return
            
        from PyQt6.QtWidgets import QDialog
        from ui_dialogs_generic import FileDeletionConfirmDialog
        dlg = FileDeletionConfirmDialog(selected, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            removed = []
            errors = 0
            for path in selected:
                try:
                    if safe_path_exists(path):
                        from utils_io import ensure_long_path
                        os.remove(ensure_long_path(path))
                        removed.append(path)
                except Exception as e:
                    logging.error(f"Failed to delete {path}: {e}")
                    errors += 1
            
            if removed or errors > 0:
                self.remove_paths_from_memory(removed)
                res_msg = AppContext.tr("anl_processed_files").format(len(removed))
                if errors > 0:
                    res_msg += f"\n{AppContext.tr('anl_errors_count').format(errors)}"
                res_msg += f"\n\n{AppContext.tr('anl_rescan_recommended')}"
                self.silent_info(AppContext.tr("anl_toolbar_title"), res_msg)

    def on_move_to_clicked(self):
        selected = self.detail_table.get_selected_files()
        if not selected:
            self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_msg_no_selection"))
            return

        # 1. Определяем начальную директорию
        start = ""
        if hasattr(self, 'last_move_to_dir') and self.last_move_to_dir and os.path.exists(self.last_move_to_dir):
            start = self.last_move_to_dir
        else:
            start = AppContext.get_sort_dir()
            
            if not start:
                import sys
                if getattr(sys, 'frozen', False):
                    start = os.path.dirname(sys.executable)
                else:
                    start = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

        # 2. Открываем QFileDialog
        title = AppContext.tr("anl_ctx_move_to") if AppContext.tr("anl_ctx_move_to") else "Переместить в..."
        d = QFileDialog.getExistingDirectory(self, title, start)
        if d:
            # Запоминаем путь в рамках сессии
            self.last_move_to_dir = d
            # Перемещаем отмеченные галочками файлы
            self.move_selected_files(d)

    def on_move_clicked(self):
        dest_dir = self.drop_zone.get_path()
        if not dest_dir or not safe_path_exists(dest_dir):
            self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_msg_select_dest"))
            return
            
        selected = self.detail_table.get_selected_files()
        if not selected:
            self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_msg_no_selection"))
            return
            
        moved = []
        errors = 0
        from utils_io import ensure_long_path
        for path in selected:
            if not safe_path_exists(path): continue
            dest_path = self.get_safe_dest_path(dest_dir, path)
                
            try:
                if smart_move_file(path, dest_path):
                    moved.append(path)
                else:
                    shutil.move(ensure_long_path(path), ensure_long_path(dest_path))
                    moved.append(path)
            except Exception as e:
                logging.error(f"Failed to move {path} to {dest_path}: {e}")
                errors += 1
        
        if moved or errors > 0:
            self.remove_paths_from_memory(moved)
            res_msg = AppContext.tr("anl_msg_move_success").format(len(moved))
            if errors > 0:
                res_msg += f"\n{AppContext.tr('anl_errors_count').format(errors)}"
            res_msg += f"\n\n{AppContext.tr('anl_rescan_recommended')}"
            self.silent_info(AppContext.tr("anl_toolbar_title"), res_msg)

    def get_safe_dest_path(self, dest_dir, src_path):
        dest_path = os.path.join(dest_dir, os.path.basename(src_path))
        base, ext = os.path.splitext(dest_path)
        counter = 1
        while os.path.exists(dest_path):
            dest_path = f"{base}_{counter}{ext}"
            counter += 1
        return dest_path

    def remove_paths_from_memory(self, paths):
        """Optimized update: removes paths from memory structures and updates UI."""
        if not paths: return
        
        path_set = set(os.path.normpath(p) for p in paths)
        
        # 1. Update full_stats
        for ext, data in self.full_stats.items():
            initial_count = len(data['files'])
            data['files'] = [f for f in data['files'] if os.path.normpath(f['path']) not in path_set]
            if len(data['files']) != initial_count:
                # Recalculate size
                data['size'] = sum(f['size'] for f in data['files'])
                data['count'] = len(data['files'])

        # 2. Update full_root_node recursively
        def remove_from_node(node):
            if 'children' not in node: return 0
            
            removed_size = 0
            new_children = []
            for child in node['children']:
                if child['type'] == 'file':
                    if os.path.normpath(child['path']) in path_set:
                        removed_size += child['size']
                    else:
                        new_children.append(child)
                else:
                    # It's a directory
                    child_removed = remove_from_node(child)
                    removed_size += child_removed
                    new_children.append(child)
            
            node['children'] = new_children
            node['size'] -= removed_size
            return removed_size

        remove_from_node(self.full_root_node)

        # 3. Refresh UI
        self.summary_table.populate(self.full_stats)
        if self.chart.current_view_node:
            # Find the same node in updated tree or use root
            updated_node = self.find_node_by_path(self.chart.current_view_node['path'], self.full_root_node)
            if updated_node:
                self.update_chart_with_node(updated_node)
            else:
                self.update_chart_with_node(self.full_root_node)
        
        self.reload_details()

    def on_chart_file_clicked(self, file_data):
        path = file_data.get('path', '')
        if not path or not os.path.exists(path):
            return
        self.preview_widget.load_file(path)
        self.update_file_info(path)
        
        self.detail_table.select_file_row(path)
        self.chart.highlight_file_on_chart(path)
        
        ext = os.path.splitext(file_data.get('name', ''))[1]
        self.summary_table.highlight_ext_row(ext)

    def on_summary_row_hovered(self, ext):
        self.chart.highlight_by_ext(ext)

    def on_detail_row_hovered(self, path):
        self.chart.set_hovered_file_on_chart(path)

    def on_chart_slice_hovered(self, data):
        active_item = getattr(self.chart, 'hovered_slice_item', None)
        active_data = active_item.data if active_item else data
        
        if active_data:
            t = active_data.get('type')
            ext = ""
            if t == 'file':
                ext = os.path.splitext(active_data.get('name', ''))[1]
            elif t == 'file_group_ext':
                ext = active_data.get('ext', '')
                
            if ext:
                self.summary_table.highlight_ext_row(ext)
            else:
                self._highlight_selected_ext_or_clear()
                
            if t == 'file':
                self.detail_table.highlight_file_row(active_data.get('path', ''))
            else:
                self.detail_table.highlight_file_row("")
        else:
            self._highlight_selected_ext_or_clear()
            self.detail_table.highlight_file_row("")

    def _highlight_selected_ext_or_clear(self):
        selected_path = getattr(self.chart, 'selected_file_path', '')
        if selected_path and os.path.exists(selected_path):
            ext = os.path.splitext(selected_path)[1]
            self.summary_table.highlight_ext_row(ext)
        else:
            self.summary_table.highlight_ext_row("")
    def move_single_file_to(self, path):
        if not path or not os.path.exists(path):
            return
            
        start = ""
        if hasattr(self, 'last_move_to_dir') and self.last_move_to_dir and os.path.exists(self.last_move_to_dir):
            start = self.last_move_to_dir
        else:
            start = AppContext.get_sort_dir()
            
            if not start:
                import sys
                if getattr(sys, 'frozen', False):
                    start = os.path.dirname(sys.executable)
                else:
                    start = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

        title = AppContext.tr("anl_ctx_move_to") if AppContext.tr("anl_ctx_move_to") else "Переместить в..."
        d = QFileDialog.getExistingDirectory(self, title, start)
        if d:
            self.last_move_to_dir = d
            self.move_single_file_to_dir(path, d)

    def move_single_file_to_selected(self, path):
        dest_dir = self.drop_zone.get_path()
        if not dest_dir or not os.path.exists(dest_dir):
            self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_msg_select_dest"))
            return
        self.move_single_file_to_dir(path, dest_dir)

    def move_single_file_to_dir(self, src_path, destination_dir):
        if not os.path.exists(src_path):
            return
        dest_path = self.get_safe_dest_path(destination_dir, src_path)
        try:
            if smart_move_file(src_path, dest_path):
                moved = (dest_path, src_path)
            else:
                shutil.move(src_path, dest_path)
                moved = (dest_path, src_path)
                
            if not hasattr(self, 'undo_history'):
                self.undo_history = []
            self.undo_history.append([moved])
            if hasattr(self, 'btn_undo'): self.btn_undo.setEnabled(True)
            
            self.remove_paths_from_memory([src_path])
            self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_msg_file_moved").format(destination_dir))
        except Exception as e:
            logging.error(f"Failed to move {src_path} to {destination_dir}: {e}")
            self.silent_info(AppContext.tr("anl_toolbar_title"), AppContext.tr("anl_err_move").format(e))

    def analyze_duplicates_in_cleaner(self, path):
        if not path or not os.path.exists(path):
            return
        shell = self.window()
        if not shell or not hasattr(shell, 'cleaner_tab'):
            return
        cleaner = shell.cleaner_tab
        cleaner.clear_folders()
        cleaner.add_folder_path(path)
        if hasattr(shell, 'switch_tab'):
            shell.switch_tab(2)
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(300, cleaner.start_scan)

    def set_sorter_permanent_inbox(self, path):
        if not path or not os.path.exists(path):
            return
        shell = self.window()
        if shell and hasattr(shell, "sorter_tab"):
            shell.sorter_tab.set_permanent_inbox(path)
