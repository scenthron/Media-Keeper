import os
import sys
import sqlite3
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from modules.cleaner.db_session import SessionDB


class TestCleanerSessionDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = SessionDB(root_dir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _seed_groups(self):
        self.db.add_groups([
            {
                "hash": "h1",
                "size": 1000,
                "files": [
                    {"real_path": r"C:\a\img1.jpg", "size": 1000},
                    {"real_path": r"C:\b\img1.jpg", "size": 1000},
                    {"real_path": r"C:\c\img1.jpg", "size": 1000},
                ],
            },
            {
                "hash": "h2",
                "size": 500,
                "files": [
                    {"real_path": r"C:\a\clip.mp4", "size": 500},
                    {"real_path": r"C:\b\clip.mp4", "size": 500},
                ],
            },
        ])

    def test_add_fetch_and_extension_filter(self):
        self._seed_groups()
        self.assertEqual(self.db.get_total_groups_count(), 2)
        self.assertEqual(self.db.get_total_groups_count(filter_exts=[".jpg"], filter_mode="include"), 1)
        self.assertEqual(self.db.get_total_groups_count(filter_exts=[".jpg"], filter_mode="exclude"), 1)

        groups = self.db.fetch_groups(offset=0, limit=10, filter_exts=[".mp4"], filter_mode="include")
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["hash"], "h2")
        self.assertEqual(len(groups[0]["files"]), 2)

    def test_sqlite_trigger_enforces_survivor_iron_rule(self):
        self._seed_groups()
        conn = sqlite3.connect(self.db.db_path)
        try:
            cur = conn.cursor()
            cur.execute("UPDATE files SET is_marked = 1 WHERE group_id = 1")
            conn.commit()
            cur.execute("SELECT COUNT(*) FROM files WHERE group_id = 1 AND is_marked = 0 AND is_deleted = 0")
            survivors = cur.fetchone()[0]
            self.assertEqual(survivors, 1)
        finally:
            conn.close()

    def test_safe_marking_and_deletion_stats_sync(self):
        self._seed_groups()
        self.db.set_files_marked_state_safe(
            [r"C:\a\img1.jpg", r"C:\b\img1.jpg", r"C:\c\img1.jpg"], 1
        )
        marked = self.db.get_all_marked_paths()
        # В группе из 3 файлов помечено максимум 2 (1 выживший всегда остаётся)
        self.assertEqual(len(marked), 2)

        stats_before = self.db.get_active_stats()
        self.assertEqual(stats_before["dupes_count"], 5)
        self.assertEqual(stats_before["groups_count"], 2)

        self.db.mark_files_deleted([r"C:\b\img1.jpg", r"C:\c\img1.jpg"])
        stats_after = self.db.get_active_stats()
        self.assertEqual(stats_after["dupes_count"], 2)
        self.assertEqual(stats_after["groups_count"], 1)
        self.assertNotIn(r"C:\b\img1.jpg", self.db.get_all_marked_paths())

    def test_zero_files_and_empty_folders(self):
        self.db.add_zero_files([r"C:\z\empty1.txt", r"C:\z\empty2.txt"])
        self.db.add_empty_folders([r"C:\empty_dir1"])

        self.db.mark_all_zero_files(1)
        self.assertEqual(len(self.db.get_global_marked_zero_files()), 2)

        self.db.mark_all_empty_folders(1)
        self.assertEqual(self.db.get_global_marked_empty_folders(), [r"C:\empty_dir1"])

        self.db.mark_folder_deleted(r"C:\empty_dir1")
        self.assertEqual(self.db.get_global_marked_empty_folders(), [])

    def test_global_autoselect_respects_protected_folder(self):
        self._seed_groups()
        source_folders = {
            r"C:\a": {"protected": True, "reference": False},
            r"C:\b": {"protected": False, "reference": False},
            r"C:\c": {"protected": False, "reference": False},
        }
        self.db.apply_global_autoselect("keep_first", source_folders)
        marked = self.db.get_all_marked_paths()
        self.assertNotIn(r"C:\a\img1.jpg", marked)
        self.assertNotIn(r"C:\a\clip.mp4", marked)
        self.assertIn(r"C:\c\img1.jpg", marked)

        # Режим protected_dupes помечает все незащищённые копии, сохраняя защищённую папку C:\a
        self.db.apply_global_autoselect("protected_dupes", source_folders)
        marked_prot = self.db.get_all_marked_paths()
        self.assertNotIn(r"C:\a\img1.jpg", marked_prot)
        self.assertNotIn(r"C:\a\clip.mp4", marked_prot)
        self.assertIn(r"C:\b\img1.jpg", marked_prot)
        self.assertIn(r"C:\c\img1.jpg", marked_prot)
        self.assertIn(r"C:\b\clip.mp4", marked_prot)

    def test_reinit_resets_session_file_cleanly(self):
        self._seed_groups()
        self.assertEqual(self.db.get_total_groups_count(), 2)
        fresh = SessionDB(root_dir=self.tmp.name)
        self.assertEqual(fresh.get_total_groups_count(), 0)


if __name__ == "__main__":
    unittest.main()
