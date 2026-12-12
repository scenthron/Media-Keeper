"""
Centralized UI theme design tokens, color palettes, and reusable QSS styles
for Media Keeper Qt widgets. Stylesheet bodies are stored in src/resources/styles/*.qss.
"""

from modules.shared.style_loader import load_qss

# Base Theme Colors (Dark Theme)
BG_MAIN = "#1e1e1e"
BG_PANEL = "#252526"
BG_CONTAINER = "#1a1a1a"
BG_DARK = "#111111"
BG_SECONDARY = "#2a2a2a"
BG_INPUT = "#333333"
BG_HOVER = "#3a3a3a"
BG_SELECTED = "#2d3748"

# Borders
BORDER_DARK = "#2d2d2d"
BORDER_DEFAULT = "#333333"
BORDER_MEDIUM = "#444444"
BORDER_LIGHT = "#555555"
BORDER_FOCUS = "#3b82f6"

# Text Colors
TEXT_PRIMARY = "#ffffff"
TEXT_SECONDARY = "#eeeeee"
TEXT_BODY = "#cccccc"
TEXT_MUTED = "#888888"
TEXT_MUTED_LIGHT = "#aaaaaa"

# Accent & Status Colors
COLOR_PRIMARY = "#3b82f6"
COLOR_PRIMARY_HOVER = "#2563eb"
COLOR_PRIMARY_LIGHT = "#60a5fa"
COLOR_PRIMARY_TEXT = "#93c5fd"

COLOR_SUCCESS = "#15803d"
COLOR_SUCCESS_HOVER = "#16a34a"
COLOR_SUCCESS_TEXT = "#4ade80"

COLOR_DANGER = "#ef4444"
COLOR_DANGER_HOVER = "#dc2626"
COLOR_DANGER_DARK = "#b91c1c"

COLOR_WARNING = "#eab308"
COLOR_WARNING_HOVER = "#ca8a04"

# Reusable QSS Styles (loaded from src/resources/styles/*.qss)
STYLE_SPLITTER = load_qss("splitter.qss")
STYLE_SLIDER_BLUE = load_qss("slider_blue.qss")
STYLE_CHECKBOX = load_qss("checkbox.qss")
STYLE_BTN_START = load_qss("btn_start.qss")
STYLE_BTN_DANGER = load_qss("btn_danger.qss")
STYLE_BTN_SECONDARY = load_qss("btn_secondary.qss")
STYLE_BTN_ACCENT = load_qss("btn_accent.qss")
STYLE_PROGRESS_BAR = load_qss("progress_bar.qss")
STYLE_CONTEXT_MENU = load_qss("context_menu.qss")
STYLE_SETTINGS_TABS = load_qss("settings_tabs.qss")
STYLE_TREE_RESULTS = load_qss("tree_results.qss")
