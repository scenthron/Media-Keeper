"""
Centralized QSS stylesheet loader with in-memory caching and PyInstaller support.
"""

import logging
import os
from typing import Dict, Optional

_CACHE: Dict[str, str] = {}


def get_styles_dir() -> str:
    """Resolve the absolute path to src/resources/styles/."""
    try:
        from config import AppContext
        found = AppContext.find_resource_dir(os.path.join("resources", "styles"))
        if found and os.path.isdir(found):
            return found
    except Exception as e:
        logging.debug(f"[style_loader] AppContext lookup failed: {e}")

    src_dir = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    return os.path.join(src_dir, "resources", "styles")


def load_qss(filename: str, replacements: Optional[Dict[str, str]] = None, use_cache: bool = True) -> str:
    """Load a QSS file from src/resources/styles/ and optionally substitute tokens."""
    cache_key = filename
    if use_cache and cache_key in _CACHE:
        content = _CACHE[cache_key]
    else:
        path = os.path.join(get_styles_dir(), filename)
        if not os.path.exists(path):
            logging.warning(f"[style_loader] QSS file not found: {path}")
            return ""
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError as e:
            logging.error(f"[style_loader] Failed to read QSS file {path}: {e}")
            return ""
        if use_cache:
            _CACHE[cache_key] = content

    if replacements:
        for key, value in replacements.items():
            content = content.replace(key, value)
    return content


def clear_qss_cache() -> None:
    """Clear the cached QSS contents (useful for hot-reload during development)."""
    _CACHE.clear()
