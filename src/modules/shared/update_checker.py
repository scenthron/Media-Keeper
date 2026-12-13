"""Проверка новых релизов Media Keeper через GitHub Releases API."""

import json
import re
import urllib.request
import urllib.error
import logging
from PyQt6.QtCore import QThread, pyqtSignal

from config import APP_VERSION

GITHUB_REPO = "scenthron/Media-Keeper"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"


def parse_version(tag: str) -> tuple[int, ...]:
    cleaned = (tag or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    return tuple(int(n) for n in nums) if nums else (0,)


def is_newer_version(latest_tag: str, current_version: str = APP_VERSION) -> bool:
    latest = parse_version(latest_tag)
    current = parse_version(current_version)
    max_len = max(len(latest), len(current))
    latest_padded = latest + (0,) * (max_len - len(latest))
    current_padded = current + (0,) * (max_len - len(current))
    return latest_padded > current_padded


def check_for_updates(current_version: str = APP_VERSION, timeout: int = 5) -> dict:
    req = urllib.request.Request(
        RELEASES_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"MediaKeeper/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        tag = str(data.get("tag_name") or "").strip()
        url = str(data.get("html_url") or RELEASES_PAGE_URL).strip()
        if not tag:
            return {"status": "error", "latest_version": "", "url": RELEASES_PAGE_URL, "error": "Empty release tag"}
        if is_newer_version(tag, current_version):
            return {"status": "update", "latest_version": tag, "url": url, "error": ""}
        return {"status": "up_to_date", "latest_version": tag, "url": url, "error": ""}
    except urllib.error.HTTPError as e:
        logging.debug(f"[UpdateChecker] HTTP error: {e.code} {e.reason}")
        return {"status": "error", "latest_version": "", "url": RELEASES_PAGE_URL, "error": f"HTTP {e.code}"}
    except Exception as e:
        logging.debug(f"[UpdateChecker] Failed to check updates: {e}")
        return {"status": "error", "latest_version": "", "url": RELEASES_PAGE_URL, "error": str(e)}


class UpdateCheckWorker(QThread):
    check_finished = pyqtSignal(dict)

    def __init__(self, current_version: str = APP_VERSION, parent=None):
        super().__init__(parent)
        self.current_version = current_version

    def run(self):
        result = check_for_updates(self.current_version)
        self.check_finished.emit(result)
