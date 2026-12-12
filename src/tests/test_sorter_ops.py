import os
import sys
import json
import time
import shutil
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from PyQt6.QtWidgets import QApplication, QDialog

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

app = QApplication.instance() or QApplication(sys.argv)

from modules.sorter.logic_files import FileOpsMixin
from modules.sorter.logic_journal import MoveJournal
from modules.sorter.workers import MoveThread
from utils_io import strip_long_path_prefix


class SyncMoveThread(MoveThread):
    """Запускает реальный MoveThread.run() синхронно в тестовом потоке."""

    def __init__(self, src, dst=None, start_time=None, parent=None):
        super().__init__(src, dst=dst, start_time=start_time, parent=None)

    def start(self, priority=None):
        self.run()


class DummyProgressDialog:
    def __init__(self, *args, **kwargs):
        self.visible = False

    def setup_for_transfer(self, count):
        pass

    def set_current_file(self, idx, filename):
        pass

    def update_bars(self, *args):
        pass

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def close(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def setParent(self, parent):
        pass

    def deleteLater(self):
        pass


class DummyMediaPlayer:
    def stop(self):
        pass

    def setSource(self, src):
        pass


class DummyViewer:
    def __init__(self):
        self.current_view_mode = 0
        self.selected_files = []
        self.removed_files = []
        self.inserted_files = []
        self.synced_queues = []
        self.active_index = 0
        self.grid_view = None
        self.list_view = None

    def get_selected_files(self):
        return list(self.selected_files)

    def clear_scene_content(self):
        pass

    def remove_files_from_view(self, paths):
        self.removed_files.extend(paths)

    def insert_files_into_view(self, items):
        self.inserted_files.extend(items)

    def sync_active_index(self, idx, scroll=False):
        self.active_index = idx

    def sync_files_queue(self, unsort_dir, queue, idx, silent=False):
        self.synced_queues.append((unsort_dir, list(queue), idx))

    def get_main_app(self):
        return None


class DummySorter(FileOpsMixin):
    def __init__(self, unsort_dir: str, to_del_dir: str = ""):
        self.UNSORT_DIR = unsort_dir
        self.TO_DEL_DIR = to_del_dir
        self.session_trash_path = None
        self.files_queue = []
        self._raw_dir_files = []
        self.current_index = 0
        self.current_file_path = None
        self.history = []
        self.config = {
            "sort_type": "name_asc",
            "filter_extensions": "",
            "filter_mode": "include",
            "filter_min_size": 0.0,
            "filter_max_size": 0.0,
            "pagination_size": 1000,
        }
        self._ignore_watcher = False
        self._pending_undo_entry = None
        self.viewer = DummyViewer()
        self.media_player = DummyMediaPlayer()
        self.virtual_folder_name = None

    def show_current_file(self):
        if self.files_queue and 0 <= self.current_index < len(self.files_queue):
            rel = self.files_queue[self.current_index]
            self.current_file_path = os.path.join(self.UNSORT_DIR, rel) if self.UNSORT_DIR else rel
        else:
            self.current_file_path = None

    def on_selection_changed(self):
        pass

    def refresh_sidebar_styling(self):
        pass

    def setFocus(self):
        pass

    def isVisible(self):
        return False


def _make_file(folder: str, name: str, content: bytes = b"data", mtime: float = None) -> str:
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class TestSorterOps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.unsort = os.path.join(self.root, "unsort")
        self.cat_a = os.path.join(self.root, "cat_a")
        self.trash = os.path.join(self.root, "trash")
        self.app_data = os.path.join(self.root, "appdata")
        for d in (self.unsort, self.cat_a, self.trash, self.app_data):
            os.makedirs(d, exist_ok=True)

        self.journal_file = os.path.join(self.app_data, "move_journal.json")
        self.old_journal_instance = MoveJournal._instance
        MoveJournal._instance = None

        self.sorter = DummySorter(self.unsort, self.trash)

        self.patchers = [
            patch("modules.sorter.logic_mover.MoveThread", SyncMoveThread),
            patch("modules.sorter.logic_mover.ProgressDialog", DummyProgressDialog),
            patch("modules.sorter.logic_mover.MoveErrorsDialog"),
            patch("modules.sorter.logic_mover.silent_warning"),
            patch("modules.sorter.logic_mover.QMessageBox.critical"),
            patch("modules.sorter.logic_mover.QTimer.singleShot"),
            patch("modules.sorter.logic_mover.DirCache.inst"),
            patch("modules.sorter.logic_journal.JOURNAL_FILE", self.journal_file),
            patch("logic_paths.get_app_data_dir", return_value=self.app_data),
            patch("modules.sorter.thumbnail_loader.ThumbnailLoader.inst"),
            patch("modules.sorter.logic_config.ConfigManager.save"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        self.mock_move_errors = self.mocks[2]
        self.mock_silent_warning = self.mocks[3]
        self.mock_dir_cache = self.mocks[6].return_value
        self.journal = MoveJournal.inst()

    def tearDown(self):
        for p in reversed(self.patchers):
            p.stop()
        MoveJournal._instance = self.old_journal_instance
        self.tmp.cleanup()

    def _seed_unsort(self, names_and_data):
        self.sorter._raw_dir_files = []
        self.sorter.files_queue = []
        paths = []
        for name, content in names_and_data:
            p = _make_file(self.unsort, name, content)
            stat = os.stat(p)
            self.sorter._raw_dir_files.append({
                "rel_path": name,
                "size": stat.st_size,
                "mtime": stat.st_mtime,
                "ctime": stat.st_ctime,
            })
            self.sorter.files_queue.append(name)
            paths.append(p)
        self.sorter.current_index = 0
        self.sorter.show_current_file()
        return paths

    def test_move_single_file(self):
        p1, p2 = self._seed_unsort([("a.jpg", b"111"), ("b.jpg", b"222")])
        self.sorter.move_current_file(self.cat_a)

        dst = os.path.join(self.cat_a, "a.jpg")
        self.assertFalse(os.path.exists(p1))
        self.assertTrue(os.path.exists(dst))
        self.assertTrue(os.path.exists(p2))
        self.assertEqual(self.sorter.files_queue, ["b.jpg"])
        self.assertEqual([f["rel_path"] for f in self.sorter._raw_dir_files], ["b.jpg"])
        self.assertEqual(len(self.sorter.history), 1)
        self.assertEqual(len(self.journal.get_entries()), 1)
        self.assertEqual(self.journal.get_entries()[0]["status"], "valid")
        self.assertTrue(self.mock_dir_cache.optimistic_update.called)

    def test_move_batch_files_and_partial_failure(self):
        p1, p2, p3 = self._seed_unsort([("a.jpg", b"1"), ("b.jpg", b"2"), ("c.jpg", b"3")])
        self.sorter.viewer.current_view_mode = 1
        self.sorter.viewer.selected_files = [p1, p2]
        self.sorter.move_current_file(self.cat_a)

        self.assertTrue(os.path.exists(os.path.join(self.cat_a, "a.jpg")))
        self.assertTrue(os.path.exists(os.path.join(self.cat_a, "b.jpg")))
        self.assertEqual(self.sorter.files_queue, ["c.jpg"])
        self.assertEqual(len(self.sorter.history), 1)
        self.assertEqual(len(self.sorter.history[0]), 2)

        # Частичная ошибка в on_move_finished
        self.sorter.move_thread = MagicMock(start_time=None)
        fake_dst = os.path.join(self.cat_a, "c.jpg")
        _make_file(self.cat_a, "c.jpg", b"3")
        self.sorter.on_move_finished(
            False,
            "partial",
            [(p3, fake_dst)],
            [(os.path.join(self.unsort, "missing.jpg"), "Access denied")],
        )
        self.assertEqual(self.sorter.files_queue, [])
        self.assertEqual(self.sorter._raw_dir_files, [])
        self.mock_move_errors.assert_called_once()

    def test_move_single_conflict_auto_renames(self):
        existing = _make_file(self.cat_a, "dup.jpg", b"existing")
        p1, = self._seed_unsort([("dup.jpg", b"incoming")])
        self.sorter.move_current_file(self.cat_a)

        self.assertFalse(os.path.exists(p1))
        self.assertTrue(os.path.exists(existing))
        moved = [f for f in os.listdir(self.cat_a) if f != "dup.jpg"]
        self.assertEqual(len(moved), 1)
        with open(os.path.join(self.cat_a, moved[0]), "rb") as f:
            self.assertEqual(f.read(), b"incoming")

    def test_move_batch_conflict_outcomes(self):
        _make_file(self.cat_a, "x.jpg", b"old_x")
        p1, p2 = self._seed_unsort([("x.jpg", b"new_x"), ("y.jpg", b"new_y")])
        self.sorter.viewer.current_view_mode = 1
        self.sorter.viewer.selected_files = [p1, p2]

        # 1. Cancel — ничего не перемещается
        with patch("modules.sorter.logic_mover.MultiFileConflictDialog") as mock_dlg:
            mock_dlg.return_value.exec.return_value = 0
            self.sorter.move_current_file(self.cat_a)
        self.assertTrue(os.path.exists(p1))
        self.assertTrue(os.path.exists(p2))

        # 2. Skip — перемещается только неконфликтный y.jpg
        with patch("modules.sorter.logic_mover.MultiFileConflictDialog") as mock_dlg:
            mock_dlg.return_value.exec.return_value = 1
            mock_dlg.return_value.result_action = "skip"
            self.sorter.move_current_file(self.cat_a)
        self.assertTrue(os.path.exists(p1))
        self.assertFalse(os.path.exists(p2))
        self.assertTrue(os.path.exists(os.path.join(self.cat_a, "y.jpg")))

        # 3. Rename — x.jpg переезжает с новым именем
        self.sorter.viewer.selected_files = [p1, os.path.join(self.unsort, "z.jpg")]
        _make_file(self.unsort, "z.jpg", b"new_z")
        with patch("modules.sorter.logic_mover.MultiFileConflictDialog") as mock_dlg:
            mock_dlg.return_value.exec.return_value = 1
            mock_dlg.return_value.result_action = "rename"
            self.sorter.move_current_file(self.cat_a)
        self.assertFalse(os.path.exists(p1))
        self.assertTrue(len(os.listdir(self.cat_a)) == 4)

    def test_move_missing_source_ignored(self):
        self.sorter.files_queue = ["ghost.jpg"]
        self.sorter.current_file_path = os.path.join(self.unsort, "ghost.jpg")
        self.sorter.move_current_file(self.cat_a)
        self.assertEqual(self.sorter.history, [])
        self.assertEqual(self.journal.get_entries(), [])

    def test_undo_single_and_batch(self):
        p1, p2 = self._seed_unsort([("u1.jpg", b"11"), ("u2.jpg", b"22")])
        self.sorter.viewer.current_view_mode = 1
        self.sorter.viewer.selected_files = [p1, p2]
        self.sorter.move_current_file(self.cat_a)
        self.assertEqual(self.sorter.files_queue, [])

        self.sorter.undo_action()
        self.assertTrue(os.path.exists(p1))
        self.assertTrue(os.path.exists(p2))
        self.assertEqual(sorted(self.sorter.files_queue), ["u1.jpg", "u2.jpg"])
        self.assertEqual(len(self.sorter._raw_dir_files), 2)
        self.assertTrue(self.sorter.viewer.inserted_files)

    def test_undo_conflict_adds_undo_suffix(self):
        p1, = self._seed_unsort([("same.jpg", b"moved_version")])
        self.sorter.move_current_file(self.cat_a)
        _make_file(self.unsort, "same.jpg", b"new_occupant")

        self.sorter.undo_action()
        restored = os.path.join(self.unsort, "same_undo_1.jpg")
        self.assertTrue(os.path.exists(restored))
        with open(restored, "rb") as f:
            self.assertEqual(f.read(), b"moved_version")
        with open(p1, "rb") as f:
            self.assertEqual(f.read(), b"new_occupant")

    def test_undo_specific_journal_entry_and_missing_target(self):
        p1, p2 = self._seed_unsort([("j1.jpg", b"1"), ("j2.jpg", b"2")])
        self.sorter.move_current_file(self.cat_a)
        self.sorter.move_current_file(self.cat_a)
        entries = self.journal.get_entries()
        self.assertEqual(len(entries), 2)

        # Откатываем более старую запись (j1.jpg — она вторая в списке, т.к. новые сверху)
        older_entry = entries[1]
        self.sorter.undo_action(journal_entry=older_entry)
        self.assertTrue(os.path.exists(p1))
        self.assertFalse(os.path.exists(p2))
        self.assertEqual(older_entry["status"], "done")

        # Удаляем j2.jpg вручную и пытаемся откатить — должно отработать без падения
        os.remove(os.path.join(self.cat_a, "j2.jpg"))
        self.sorter.undo_action(journal_entry=entries[0])
        self.assertFalse(os.path.exists(p2))

    def test_delete_file_to_trash_and_undo(self):
        p1, = self._seed_unsort([("del.jpg", b"bye")])
        self.sorter.session_trash_path = self.trash
        self.sorter.delete_file()

        self.assertFalse(os.path.exists(p1))
        self.assertTrue(os.path.exists(os.path.join(self.trash, "del.jpg")))
        self.assertEqual(self.sorter.files_queue, [])

        # Откат возвращает файл из корзины
        self.sorter.undo_action()
        self.assertTrue(os.path.exists(p1))
        self.assertFalse(os.path.exists(os.path.join(self.trash, "del.jpg")))

        # Если корзина не задана — показывается silent_warning
        self.sorter.session_trash_path = None
        self.sorter.TO_DEL_DIR = ""
        self.sorter.delete_file()
        self.mock_silent_warning.assert_called_once()

    def test_delete_files_permanently_virtual_and_normal(self):
        # 1. Виртуальная папка
        vf1 = _make_file(self.unsort, "v1.jpg", b"v1")
        vf2 = _make_file(self.unsort, "v2.jpg", b"v2")
        self.sorter.load_virtual_files([vf1, vf2], "Dropped Files")

        with patch("modules.sorter.logic_mover.FileDeletionConfirmDialog") as mock_dlg, \
             patch("modules.sorter.logic_mover.QFile.moveToTrash", side_effect=lambda p: (os.remove(p) is None, p)):
            mock_dlg.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.sorter.delete_files_permanently([vf1])

        self.assertFalse(os.path.exists(vf1))
        self.assertEqual(len(self.sorter.files_queue), 1)
        self.assertEqual(len(self.sorter._raw_dir_files), 1)

        # 2. Обычная папка — удаление последнего файла не должно воскрешать его в очереди
        self.sorter.UNSORT_DIR = self.unsort
        self.sorter.virtual_folder_name = None
        n1, = self._seed_unsort([("only.jpg", b"only")])

        with patch("modules.sorter.logic_mover.FileDeletionConfirmDialog") as mock_dlg, \
             patch("modules.sorter.logic_mover.QFile.moveToTrash", side_effect=lambda p: (os.remove(p) is None, p)):
            mock_dlg.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.sorter.delete_files_permanently([n1])

        self.assertFalse(os.path.exists(n1))
        self.assertEqual(self.sorter.files_queue, [])
        self.assertEqual(self.sorter._raw_dir_files, [])

    def test_virtual_folder_load_sort_and_move(self):
        f_small = _make_file(self.root, "small.jpg", b"a", mtime=1000.0)
        f_big = _make_file(self.root, "big.jpg", b"a" * 500, mtime=2000.0)
        f_mid = _make_file(self.root, "mid.jpg", b"a" * 100, mtime=3000.0)

        self.sorter.config["filter_extensions"] = ".png"
        self.sorter.config["filter_min_size"] = 10.0

        self.sorter.load_virtual_files([f_small, f_big, f_mid], "Dropped Files")
        # Фильтры сброшены
        self.assertEqual(self.sorter.config["filter_extensions"], "")
        self.assertEqual(self.sorter.config["filter_min_size"], 0.0)
        self.assertEqual(len(self.sorter.files_queue), 3)

        # Сортировка по размеру
        self.sorter.apply_sorting_to_queue("size_desc", trigger_sync=False)
        self.assertEqual([os.path.basename(p) for p in self.sorter.files_queue], ["big.jpg", "mid.jpg", "small.jpg"])
        self.sorter.apply_sorting_to_queue("size_asc", trigger_sync=False)
        self.assertEqual([os.path.basename(p) for p in self.sorter.files_queue], ["small.jpg", "mid.jpg", "big.jpg"])

        # Сортировка по дате изменения
        self.sorter.apply_sorting_to_queue("mtime_desc", trigger_sync=False)
        self.assertEqual([os.path.basename(p) for p in self.sorter.files_queue], ["mid.jpg", "big.jpg", "small.jpg"])
        self.sorter.apply_sorting_to_queue("mtime_asc", trigger_sync=False)
        self.assertEqual([os.path.basename(p) for p in self.sorter.files_queue], ["small.jpg", "big.jpg", "mid.jpg"])

        # Проверка записи virtual_session.json
        with open(os.path.join(self.app_data, "virtual_session.json"), "r", encoding="utf-8") as f:
            sess = json.load(f)
        self.assertEqual(len(sess["files"]), 3)

        # Перемещение файла из виртуальной папки
        self.sorter.current_index = 0
        self.sorter.show_current_file()
        self.sorter.move_current_file(self.cat_a)
        self.assertFalse(os.path.exists(f_small))
        self.assertTrue(os.path.exists(os.path.join(self.cat_a, "small.jpg")))
        remaining = [os.path.basename(strip_long_path_prefix(p)) for p in self.sorter.files_queue]
        self.assertEqual(sorted(remaining), ["big.jpg", "mid.jpg"])


if __name__ == "__main__":
    unittest.main()
