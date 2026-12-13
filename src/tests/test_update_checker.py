import io
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from modules.shared.update_checker import parse_version, is_newer_version, check_for_updates


class _FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class TestUpdateChecker(unittest.TestCase):
    def test_parse_and_compare_versions(self):
        self.assertEqual(parse_version("v1.4.0"), (1, 4, 0))
        self.assertEqual(parse_version("1.5.2-beta"), (1, 5, 2))
        self.assertTrue(is_newer_version("v1.4.1", "1.4.0"))
        self.assertTrue(is_newer_version("v2.0", "1.9.9"))
        self.assertFalse(is_newer_version("v1.4.0", "1.4.0"))
        self.assertFalse(is_newer_version("v1.3.9", "1.4.0"))

    def test_check_for_updates_outcomes(self):
        payload_new = json.dumps({"tag_name": "v9.9.9", "html_url": "https://github.com/scenthron/Media-Keeper/releases/tag/v9.9.9"}).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_FakeResp(payload_new)):
            res = check_for_updates("1.4.0")
        self.assertEqual(res["status"], "update")
        self.assertEqual(res["latest_version"], "v9.9.9")

        payload_same = json.dumps({"tag_name": "v1.4.0", "html_url": "https://github.com/scenthron/Media-Keeper/releases/tag/v1.4.0"}).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_FakeResp(payload_same)):
            res = check_for_updates("1.4.0")
        self.assertEqual(res["status"], "up_to_date")

        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            res = check_for_updates("1.4.0")
        self.assertEqual(res["status"], "error")


if __name__ == "__main__":
    unittest.main()
