import os
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

app = QApplication.instance() or QApplication(sys.argv)

from modules.cleaner.workers_move import SessionMoveWorker, SessionDeleteWorker


def _create_file(path: str, data: bytes = b"payload") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


class TestCleanerMoveWorker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.src_dir = os.path.join(self.root, "src")
        self.dest_dir = os.path.join(self.root, "dest")
        os.makedirs(self.src_dir, exist_ok=True)
        os.makedirs(self.dest_dir, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _run_move(self, items, rename_idx=0, preserve_struct=False, explicit_mapping=False):
        worker = SessionMoveWorker(items, self.dest_dir, rename_idx, preserve_struct, explicit_mapping)
        results = {}
        worker.finished.connect(lambda moved, errors, groups: results.update(
            moved=moved, errors=errors, groups=groups
        ))
        worker.run()
        return results

    def test_rename_strategies_and_collisions(self):
        # Strategy 0: standard + collision -> "dup (1).jpg"
        _create_file(os.path.join(self.dest_dir, "dup.jpg"), b"existing")
        f0 = _create_file(os.path.join(self.src_dir, "dup.jpg"), b"new0")
        res0 = self._run_move([{"src": f0, "group_index": 1}], rename_idx=0)
        self.assertEqual(res0["errors"], 0)
        self.assertEqual(res0["moved"], [f0])
        self.assertEqual(res0["groups"], {1})
        self.assertTrue(os.path.exists(os.path.join(self.dest_dir, "dup (1).jpg")))

        # Strategy 1: _duple + collision -> "mark_duple (1).jpg"
        _create_file(os.path.join(self.dest_dir, "mark_duple.jpg"), b"existing_duple")
        f1 = _create_file(os.path.join(self.src_dir, "mark.jpg"), b"new1")
        res1 = self._run_move([{"src": f1, "group_index": 2}], rename_idx=1)
        self.assertEqual(res1["errors"], 0)
        self.assertTrue(os.path.exists(os.path.join(self.dest_dir, "mark_duple (1).jpg")))

        # Strategy 2: random 6-char hex suffix
        f2 = _create_file(os.path.join(self.src_dir, "rand.jpg"), b"new2")
        res2 = self._run_move([{"src": f2, "group_index": 3}], rename_idx=2)
        self.assertEqual(res2["errors"], 0)
        matches = [n for n in os.listdir(self.dest_dir) if re.match(r"^rand_[0-9a-f]{6}\.jpg$", n)]
        self.assertEqual(len(matches), 1)

    def test_preserve_structure_and_explicit_mapping(self):
        nested = _create_file(os.path.join(self.src_dir, "sub", "deep", "img.jpg"), b"nested")
        res = self._run_move([{"src": nested, "group_index": 5}], rename_idx=0, preserve_struct=True)
        self.assertEqual(res["errors"], 0)
        self.assertFalse(os.path.exists(nested))
        found = []
        for r, _, files in os.walk(self.dest_dir):
            if "img.jpg" in files:
                found.append(os.path.join(r, "img.jpg"))
        self.assertEqual(len(found), 1)
        self.assertIn(os.path.join("sub", "deep", "img.jpg"), found[0])

        # Explicit mapping
        exp_src = _create_file(os.path.join(self.src_dir, "a.jpg"), b"exp")
        exp_dst = os.path.join(self.dest_dir, "custom", "renamed.jpg")
        res_exp = self._run_move([{"src": exp_src, "dst": exp_dst, "group_index": 6}], explicit_mapping=True)
        self.assertEqual(res_exp["errors"], 0)
        self.assertTrue(os.path.exists(exp_dst))
        self.assertFalse(os.path.exists(exp_src))

    def test_missing_source_and_stop_event(self):
        missing = os.path.join(self.src_dir, "ghost.jpg")
        f1 = _create_file(os.path.join(self.src_dir, "ok.jpg"), b"ok")
        res = self._run_move([{"src": missing, "group_index": 1}, {"src": f1, "group_index": 2}])
        self.assertEqual(res["errors"], 1)
        self.assertEqual(res["moved"], [f1])
        self.assertEqual(res["groups"], {2})

        # Stop before run
        f2 = _create_file(os.path.join(self.src_dir, "stay.jpg"), b"stay")
        worker = SessionMoveWorker([{"src": f2, "group_index": 3}], self.dest_dir, 0, False)
        worker.stop()
        out = {}
        worker.finished.connect(lambda moved, errors, groups: out.update(moved=moved, errors=errors))
        worker.run()
        self.assertEqual(out["moved"], [])
        self.assertTrue(os.path.exists(f2))

    def test_delete_worker_files_and_folders(self):
        f1 = _create_file(os.path.join(self.src_dir, "del1.jpg"), b"1")
        f2 = _create_file(os.path.join(self.src_dir, "del2.jpg"), b"2")

        # Hard delete
        w_hard = SessionDeleteWorker([f1], is_folders=False, use_trash=False)
        res_hard = {}
        w_hard.finished.connect(lambda deleted, errs: res_hard.update(deleted=deleted, errs=errs))
        w_hard.run()
        self.assertEqual(res_hard["deleted"], [f1])
        self.assertEqual(res_hard["errs"], [])
        self.assertFalse(os.path.exists(f1))

        # Trash delete (mocked so Windows Recycle Bin is untouched)
        with patch("PyQt6.QtCore.QFile.moveToTrash", side_effect=lambda p: (os.remove(p) is None, p)):
            w_trash = SessionDeleteWorker([f2], is_folders=False, use_trash=True)
            res_trash = {}
            w_trash.finished.connect(lambda deleted, errs: res_trash.update(deleted=deleted, errs=errs))
            w_trash.run()
        self.assertEqual(res_trash["deleted"], [f2])
        self.assertFalse(os.path.exists(f2))

        # Empty folder delete
        empty_dir = os.path.join(self.src_dir, "empty_sub")
        os.makedirs(empty_dir, exist_ok=True)
        w_dir = SessionDeleteWorker([empty_dir], is_folders=True)
        res_dir = {}
        w_dir.finished.connect(lambda deleted, errs: res_dir.update(deleted=deleted, errs=errs))
        w_dir.run()
        self.assertEqual(res_dir["deleted"], [empty_dir])
        self.assertFalse(os.path.exists(empty_dir))


if __name__ == "__main__":
    unittest.main()
