import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from modules.cleaner.in_memory_selection import InMemorySelection


def _item(fid, path, size=100, mtime=1000.0, is_protected=False, is_reference=False):
    return {
        "id": fid,
        "path": path,
        "size": size,
        "mtime": mtime,
        "is_protected": is_protected,
        "is_reference": is_reference,
    }


class TestCleanerSelection(unittest.TestCase):
    def test_iron_rule_1_always_keeps_one_survivor(self):
        groups = {
            1: [_item(1, r"C:\a\f1.jpg"), _item(2, r"C:\b\f2.jpg"), _item(3, r"C:\c\f3.jpg")],
        }
        sel = InMemorySelection(groups, set(), enforce_survivor_rule=True)
        self.assertTrue(sel.mark_file(1, 1))
        self.assertTrue(sel.mark_file(2, 1))
        # Последний выживший не может быть помечен
        self.assertFalse(sel.mark_file(3, 1))
        self.assertFalse(sel.can_mark(3, 1))
        self.assertEqual(sel.get_marked(), {1, 2})

    def test_protected_files_cannot_be_marked_and_allow_marking_others(self):
        groups = {
            1: [
                _item(1, r"C:\safe\orig.jpg", is_protected=True),
                _item(2, r"C:\dup\copy1.jpg"),
                _item(3, r"C:\dup\copy2.jpg"),
            ]
        }
        sel = InMemorySelection(groups, {1}, enforce_survivor_rule=True)
        self.assertFalse(sel.mark_file(1, 1))
        self.assertTrue(sel.mark_file(2, 1))
        self.assertTrue(sel.mark_file(3, 1))
        self.assertEqual(sel.get_marked(), {2, 3})

    def test_smart_filters_all_strategies(self):
        base_files = [
            _item(1, os.path.join("C:", os.sep, "a", "x.jpg"), size=100, mtime=100.0),
            _item(2, os.path.join("C:", os.sep, "a", "b", "c", "very_long_name.jpg"), size=500, mtime=300.0),
            _item(3, os.path.join("C:", os.sep, "a", "b", "mid.jpg"), size=300, mtime=200.0),
        ]
        cases = [
            ("keep_first", {2, 3}),
            ("keep_last", {1, 2}),
            ("keep_shortest", {2, 3}),
            ("keep_longest", {1, 3}),
            ("keep_newest", {1, 3}),
            ("keep_oldest", {2, 3}),
            ("keep_shallow", {2, 3}),
            ("keep_deep", {1, 3}),
            ("keep_largest", {1, 3}),
            ("keep_smallest", {2, 3}),
        ]
        for mode, expected_marked in cases:
            with self.subTest(mode=mode):
                sel = InMemorySelection({1: list(base_files)}, set(), enforce_survivor_rule=True)
                sel.apply_smart_filter(mode)
                self.assertEqual(sel.get_marked(), expected_marked)

    def test_protected_and_reference_dupes(self):
        groups = {
            1: [
                _item(1, r"C:\ref\a.jpg", is_protected=True, is_reference=True),
                _item(2, r"C:\prot\b.jpg", is_protected=True, is_reference=False),
                _item(3, r"C:\tmp\c.jpg"),
            ],
            2: [
                _item(4, r"C:\ref\d.jpg", is_reference=True),
                _item(5, r"C:\tmp\e.jpg"),
            ],
        }
        sel_prot = InMemorySelection(groups, {1, 2}, enforce_survivor_rule=True)
        sel_prot.apply_smart_filter("protected_dupes")
        self.assertEqual(sel_prot.get_marked(), {3})

        sel_ref = InMemorySelection(groups, {1, 2}, enforce_survivor_rule=True)
        sel_ref.apply_smart_filter("reference_dupes")
        self.assertEqual(sel_ref.get_marked(), {3, 5})

    def test_cumulative_filters_preserve_marks_and_survivor(self):
        groups = {
            1: [
                _item(1, r"C:\a\1.jpg", size=100, mtime=10.0),
                _item(2, r"C:\b\2.jpg", size=200, mtime=20.0),
                _item(3, r"C:\c\3.jpg", size=300, mtime=30.0),
            ]
        }
        sel = InMemorySelection(groups, set(), enforce_survivor_rule=True)
        sel.apply_path_filter(lambda p: r"\a" in p.lower())
        self.assertEqual(sel.get_marked(), {1})

        # Второй проход не снимает отметку с 1 и оставляет самого нового (3)
        sel.apply_smart_filter("keep_newest")
        self.assertEqual(sel.get_marked(), {1, 2})

        # Даже повторный агрессивный фильтр не может пометить последний файл (3)
        sel.apply_path_filter(lambda p: True)
        self.assertEqual(sel.get_marked(), {1, 2})

    def test_protect_directory_and_remove_marked(self):
        groups = {
            1: [_item(1, r"C:\keep\a.jpg"), _item(2, r"C:\other\a.jpg")],
            2: [_item(3, r"C:\x\b.jpg"), _item(4, r"C:\y\b.jpg")],
        }
        sel = InMemorySelection(groups, set(), enforce_survivor_rule=True)
        sel.mark_file(1, 1)
        sel.protect_directory(r"C:\keep")
        # В группе 1: 1 снят и защищён, 2 помечен; группа 2 не затронута
        self.assertEqual(sel.get_marked(), {2})

        sel.remove_marked_from_groups({2, 3, 4})
        self.assertEqual(sel.get_marked(), set())
        self.assertEqual(list(sel.get_group_files().keys()), [1])

    def test_enforce_survivor_rule_disabled_for_similar_tab(self):
        groups = {
            1: [_item(1, r"C:\a.jpg", is_protected=True), _item(2, r"C:\b.jpg"), _item(3, r"C:\c.jpg")],
            2: [_item(4, r"C:\d.jpg"), _item(5, r"C:\e.jpg")],
        }
        sel = InMemorySelection(groups, {1}, enforce_survivor_rule=False)
        self.assertTrue(sel.mark_file(4, 2))
        self.assertTrue(sel.mark_file(5, 2))
        self.assertFalse(sel.mark_file(1, 1))  # protected всё равно неприкосновенны


if __name__ == "__main__":
    unittest.main()
