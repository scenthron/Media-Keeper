"""Единая библиотека дизайна и UI-компонентов в стиле макета v1.16.

Все цвета, скругления, отступы, QSS-правила и базовые визуальные примитивы
хранятся здесь централизованно, чтобы любые правки внешнего вида делались
в одном месте.
"""

import os
from typing import List, Optional, Tuple

from PyQt6.QtCore import QDate, QEvent, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QDateEdit,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from config import AppContext


def _icons_dir_url() -> str:
    d = AppContext.find_resource_dir("icons")
    if not d:
        d = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "icons"))
    return os.path.abspath(d).replace("\\", "/")


def icon_file(name: str) -> str:
    d = AppContext.find_resource_dir("icons")
    if not d:
        d = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "icons"))
    return os.path.join(d, name)


_ICONS_URL = _icons_dir_url()

# ── Палитра ───────────────────────────────────────────────────────────────────
DS_BG_MAIN = "#1e1e1e"
DS_BG_WORKSPACE = "#18181a"
DS_BG_SIDEBAR = "#202023"
DS_BG_PANEL = "#252526"
DS_BG_CARD = "#2d2d30"
DS_BG_INPUT = "#1e1e21"
DS_BG_HOVER = "#37373d"

DS_BORDER_BASE = "#3c3c3c"
DS_BORDER_CARD = "#35353a"
DS_BORDER_PILL = "#4b4b4b"

DS_TEXT_PRIMARY = "#e0e0e0"
DS_TEXT_MUTED = "#9aa0a6"
DS_ACCENT_BLUE = "#3b82f6"
DS_ACCENT_GREEN = "#22c55e"
DS_ACCENT_RED = "#ef4444"

# ── QSS-токены ────────────────────────────────────────────────────────────────
SCROLLBAR_QSS = """
QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 2px 0 2px 0;
}
QScrollBar::handle:vertical {
    background: #3f3f46;
    min-height: 28px;
    border-radius: 3px;
}
QScrollBar::handle:vertical:hover {
    background: #52525b;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    height: 0px;
    background: none;
}
QScrollBar:horizontal {
    background: transparent;
    height: 7px;
    margin: 0 2px 0 2px;
}
QScrollBar::handle:horizontal {
    background: #3f3f46;
    min-width: 28px;
    border-radius: 3px;
}
QScrollBar::handle:horizontal:hover {
    background: #52525b;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    width: 0px;
    background: none;
}
"""

PILL_DEFAULT_QSS = """
QPushButton {
    background: #333333;
    color: #cccccc;
    border: 1px solid #4b4b4b;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 11.5px;
    font-family: "Segoe UI", sans-serif;
}
QPushButton:hover { background: #404044; color: #ffffff; }
QPushButton:disabled { opacity: 0.45; color: #777777; }
"""

PILL_MINI_QSS = """
QPushButton {
    background: #2f2f35;
    color: #dddddd;
    border: 1px solid #484850;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
    font-family: "Segoe UI", sans-serif;
}
QPushButton:hover { background: #3f3f48; color: #ffffff; }
"""

PILL_ACTIVE_QSS = """
QPushButton {
    background: #3b82f6;
    color: #ffffff;
    border: 1px solid #3b82f6;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 11.5px;
    font-weight: 600;
    font-family: "Segoe UI", sans-serif;
}
QPushButton:hover { background: #2563eb; }
"""

PILL_ASSIGN_QSS = """
QPushButton {
    background: #16a34a;
    color: #ffffff;
    border: 1px solid #22c55e;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 11.5px;
    font-weight: 700;
    font-family: "Segoe UI", sans-serif;
}
QPushButton:hover { background: #15803d; }
"""

PILL_DANGER_QSS = """
QPushButton {
    background: rgba(239, 68, 68, 50);
    color: #fecaca;
    border: 1px solid #ef4444;
    border-radius: 5px;
    padding: 3px 9px;
    font-size: 11.5px;
    font-weight: 600;
    font-family: "Segoe UI", sans-serif;
}
QPushButton:hover { background: rgba(239, 68, 68, 95); color: #ffffff; }
"""

PILL_DANGER_SOLID_QSS = """
QPushButton {
    background: #b91c1c;
    color: #ffffff;
    border: 1px solid #ef4444;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 11.5px;
    font-weight: 700;
    font-family: "Segoe UI", sans-serif;
}
"""

SEARCH_INPUT_QSS = """
QLineEdit {
    background: #1e1e21;
    color: #e0e0e0;
    border: 1px solid #3c3c3c;
    border-radius: 6px;
    padding: 4px 26px 4px 10px;
    font-size: 12px;
    font-family: "Segoe UI", sans-serif;
}
QLineEdit:focus { border: 1px solid #3b82f6; }
"""

COMPACT_INPUT_QSS = """
QLineEdit {
    background: #1e1e21;
    color: #e5e7eb;
    border: 1px solid #4b4b4b;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
    font-family: "Segoe UI", sans-serif;
}
QLineEdit:focus { border: 1px solid #3b82f6; }
"""

COMBO_COMPACT_QSS = f"""
QComboBox {{
    background: #333333;
    color: #cccccc;
    border: 1px solid #4b4b4b;
    border-radius: 4px;
    padding: 3px 20px 3px 8px;
    font-size: 11.5px;
    font-family: "Segoe UI", sans-serif;
    min-height: 22px;
}}
QComboBox:hover {{ background: #404044; color: #ffffff; }}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow {{
    image: url("{_ICONS_URL}/chevron-down.svg");
    width: 10px;
    height: 10px;
}}
QComboBox QAbstractItemView {{
    background: #252529;
    color: #e0e0e0;
    border: 1px solid #4b4b4b;
    selection-background-color: #3b82f6;
    selection-color: #ffffff;
    outline: none;
    padding: 2px;
}}
"""

CHECKBOX_QSS = f"""
QCheckBox {{
    color: #e0e0e0;
    font-size: 12px;
    spacing: 6px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #6b7280;
    background: rgba(20, 20, 24, 210);
}}
QCheckBox::indicator:hover {{ border-color: #3b82f6; }}
QCheckBox::indicator:checked {{
    background: #22c55e;
    border-color: #22c55e;
    image: url("{_ICONS_URL}/check_white.svg");
}}
"""

DESC_EDITOR_QSS = """
QTextEdit {
    background: #1e1e21;
    color: #e0e0e0;
    border: 1px solid #3c3c3c;
    border-radius: 5px;
    padding: 5px 8px;
    font-size: 12px;
    font-family: "Segoe UI", sans-serif;
}
QTextEdit:focus { border: 1px solid #3b82f6; }
"""

DATE_EDIT_QSS = f"""
QDateEdit {{
    background: #1e1e21;
    color: #e5e7eb;
    border: 1px solid #4b4b4b;
    border-radius: 4px;
    padding: 2px 18px 2px 6px;
    font-size: 11px;
    font-family: "Segoe UI", sans-serif;
    min-height: 22px;
}}
QDateEdit:hover {{ border-color: #6b7280; }}
QDateEdit:focus {{ border-color: #3b82f6; }}
QDateEdit::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    border: none;
    background: transparent;
}}
QDateEdit::down-arrow {{
    image: url("{_ICONS_URL}/chevron-down.svg");
    width: 10px;
    height: 10px;
}}
QCalendarWidget QWidget {{
    background: #252529;
    color: #e5e7eb;
    alternate-background-color: #202024;
}}
QCalendarWidget QToolButton {{
    background: #333338;
    color: #ffffff;
    border: 1px solid #4b4b52;
    border-radius: 4px;
    padding: 3px 6px;
}}
QCalendarWidget QToolButton:hover {{ background: #3b82f6; }}
QCalendarWidget QAbstractItemView:enabled {{
    background: #1e1e21;
    color: #e5e7eb;
    selection-background-color: #3b82f6;
    selection-color: #ffffff;
}}
"""


# ── Работа с цветом и контрастом ──────────────────────────────────────────────
def parse_style_colors(style: str) -> Tuple[str, str, bool, str]:
    """Извлекает (c1, c2, use_gradient, direction) из строки стиля тега."""
    s = (style or "").strip()
    if "linear-gradient" in s:
        import re
        cols = re.findall(r"#[0-9a-fA-F]{3,8}", s)
        dir_m = re.search(r"linear-gradient\(\s*([^,]+),", s)
        grad_dir = dir_m.group(1).strip() if dir_m else "90deg"
        c1 = cols[0] if len(cols) >= 1 else "#2563eb"
        c2 = cols[1] if len(cols) >= 2 else c1
        return c1, c2, True, grad_dir
    import re
    cols = re.findall(r"#[0-9a-fA-F]{3,8}", s)
    c1 = cols[0] if cols else "#2563eb"
    return c1, c1, False, "90deg"


def _hex_luminance(hex_color: str) -> float:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return 0.0
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return 0.299 * r + 0.587 * g + 0.114 * b
    except ValueError:
        return 0.0


def get_contrast_text_color(style: str) -> str:
    """Возвращает контрастный цвет текста (#111827 или #ffffff) для фона тега."""
    c1, c2, use_grad, _ = parse_style_colors(style)
    lum = (_hex_luminance(c1) + _hex_luminance(c2)) / 2.0 if use_grad else _hex_luminance(c1)
    return "#111827" if lum > 148 else "#ffffff"


def format_tag_qss(style: str, radius: int = 12, extra: str = "") -> str:
    c1, c2, use_grad, grad_dir = parse_style_colors(style)
    if use_grad:
        if grad_dir == "180deg":
            bg = f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c1}, stop:1 {c2})"
        elif grad_dir == "135deg":
            bg = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c1}, stop:1 {c2})"
        else:
            bg = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c1}, stop:1 {c2})"
    else:
        bg = c1
    fg = get_contrast_text_color(style)
    return f"background: {bg}; border-radius: {radius}px; color: {fg}; border: 1px solid rgba(255,255,255,35); {extra}"


def make_design_pill(text: str, variant: str = "default", icon_name: str = "", tooltip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        b.setToolTip(tooltip)
    styles = {
        "default": PILL_DEFAULT_QSS,
        "mini": PILL_MINI_QSS,
        "active": PILL_ACTIVE_QSS,
        "assign": PILL_ASSIGN_QSS,
        "danger": PILL_DANGER_QSS,
        "danger_solid": PILL_DANGER_SOLID_QSS,
    }
    b.setStyleSheet(styles.get(variant, PILL_DEFAULT_QSS))
    if icon_name:
        ic = AppContext.get_cached_icon(icon_name)
        if not ic.isNull():
            b.setIcon(ic)
            b.setIconSize(QSize(13, 13))
    return b


# ── Векторные компоненты ──────────────────────────────────────────────────────
class DesignTagChip(QWidget):
    """Тег-чип на QPainter: градиенты, ровный кружок, точная центровка эмодзи, без багов QSS."""

    left_clicked = pyqtSignal(str)
    right_clicked = pyqtSignal(str)

    def __init__(
        self,
        tag_uuid: str,
        name: str,
        icon: str = "",
        style: str = "background:#2563eb",
        count: Optional[int] = None,
        prefix: str = "",
        selected: bool = False,
        negated: bool = False,
        dimmed: bool = False,
        hashtag: bool = False,
        compact: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.tag_uuid = tag_uuid
        self.name = name
        self.icon_txt = icon if (not hashtag and not negated) else ""
        self.style_str = style
        self.c1, self.c2, self.use_grad, self.grad_dir = parse_style_colors(style)
        self.count = count
        self.prefix = prefix
        self.selected = selected
        self.negated = negated
        self.dimmed = dimmed
        self.hashtag = hashtag
        self.compact = compact

        h = 20 if compact else 24
        self.setFixedHeight(h)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._font = QFont("Segoe UI", 9)
        self._font.setPixelSize(10 if compact else 12)
        if compact:
            self._font.setWeight(QFont.Weight.DemiBold)
        if negated:
            self._font.setStrikeOut(True)
        self._cnt_font = QFont("Segoe UI", 8)
        self._cnt_font.setPixelSize(10)

        fm = QFontMetrics(self._font)
        label_txt = f"{prefix}{name}"
        w = fm.horizontalAdvance(label_txt)
        if count is not None:
            w += 5 + QFontMetrics(self._cnt_font).horizontalAdvance(str(count))
        left_pad = (23 if compact else 29) if self.icon_txt else (7 if compact else 10)
        right_pad = 7 if compact else 10
        self.setFixedWidth(left_pad + w + right_pad)

        if dimmed:
            eff = QGraphicsOpacityEffect(self)
            eff.setOpacity(0.32)
            self.setGraphicsEffect(eff)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = float(self.width()), float(self.height())
        inset = 1.0 if self.selected or self.negated else 0.5
        rect = QRectF(inset, inset, w - 2 * inset, h - 2 * inset)
        rad = rect.height() / 2.0

        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, rad, rad)
        p.setClipPath(clip_path)

        if self.hashtag:
            if self.selected:
                p.fillPath(clip_path, QColor("#2563eb"))
        elif self.negated:
            p.fillPath(clip_path, QColor(185, 28, 28, 56))
        elif self.use_grad:
            if self.grad_dir == "180deg":
                g = QLinearGradient(0, 0, 0, h)
            elif self.grad_dir == "135deg":
                g = QLinearGradient(0, 0, w, h)
            else:
                g = QLinearGradient(0, 0, w, 0)
            g.setColorAt(0.0, QColor(self.c1))
            g.setColorAt(1.0, QColor(self.c2))
            p.fillPath(clip_path, g)
        else:
            p.fillPath(clip_path, QColor(self.c1))

        if self.icon_txt:
            d = rect.height()
            c_rect = QRectF(rect.left(), rect.top(), d, d)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 82))
            p.drawEllipse(c_rect)

            ic_font = QFont("Segoe UI Emoji")
            ic_font.setPixelSize(11 if self.compact else 14)
            p.setFont(ic_font)
            p.setPen(QColor("#ffffff"))
            br = QFontMetrics(ic_font).tightBoundingRect(self.icon_txt)
            if not br.isEmpty():
                dx = c_rect.center().x() - br.center().x()
                dy = c_rect.center().y() - br.center().y()
                p.drawText(QPointF(dx, dy), self.icon_txt)
            else:
                p.drawText(c_rect, Qt.AlignmentFlag.AlignCenter, self.icon_txt)

        if self.hashtag:
            fg = QColor("#ffffff" if self.selected else "#93c5fd")
        elif self.negated:
            fg = QColor("#fecaca")
        else:
            fg = QColor(get_contrast_text_color(self.style_str))

        p.setFont(self._font)
        p.setPen(fg)
        tx = (23.0 if self.compact else 29.0) if self.icon_txt else (7.0 if self.compact else 10.0)
        label_txt = f"{self.prefix}{self.name}"
        p.drawText(QRectF(tx, 0, w - tx - 6, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label_txt)

        if self.count is not None:
            lw = QFontMetrics(self._font).horizontalAdvance(label_txt)
            cnt_col = QColor(fg)
            cnt_col.setAlphaF(0.78)
            p.setFont(self._cnt_font)
            p.setPen(cnt_col)
            p.drawText(QRectF(tx + lw + 5, 0, w - (tx + lw + 5) - 5, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(self.count))

        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.selected and not self.hashtag:
            p.setPen(QPen(QColor("#ffffff"), 2.0))
        elif self.hashtag:
            p.setPen(QPen(QColor("#3b82f6" if self.selected else "#60a5fa"), 1.0))
        elif self.negated:
            p.setPen(QPen(QColor("#ef4444"), 1.5))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
        p.drawRoundedRect(rect, rad, rad)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.left_clicked.emit(self.tag_uuid)
        elif event.button() == Qt.MouseButton.RightButton:
            self.right_clicked.emit(self.tag_uuid)
        event.accept()


class DesignStarRating(QWidget):
    """Гладкие векторные SVG-звёзды (статичные или интерактивные)."""

    star_clicked = pyqtSignal(int)

    def __init__(self, rating: int = 0, max_stars: int = 5, star_size: int = 16, interactive: bool = False, parent=None):
        super().__init__(parent)
        self.max_stars = max_stars
        self.star_size = star_size
        self.interactive = interactive
        self.setStyleSheet("background: transparent; border: none;")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2 if star_size >= 15 else 1)

        self._pm_filled = self._render_svg(icon_file("star_filled.svg"), star_size)
        self._pm_empty = self._render_svg(icon_file("star_empty.svg"), star_size)
        self._items: List[QLabel] = []

        for i in range(1, max_stars + 1):
            if interactive:
                btn = QPushButton()
                btn.setFixedSize(star_size + 4, star_size + 4)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet("background: transparent; border: none; padding: 0;")
                btn.setIconSize(QSize(star_size, star_size))
                btn.clicked.connect(lambda _=False, num=i: self.star_clicked.emit(num))
                lay.addWidget(btn)
                self._items.append(btn)  # type: ignore[arg-type]
            else:
                lbl = QLabel()
                lbl.setFixedSize(star_size, star_size)
                lbl.setStyleSheet("background: transparent; border: none;")
                lay.addWidget(lbl)
                self._items.append(lbl)

        self.set_rating(rating)

    def set_rating(self, rating: int) -> None:
        for i, w in enumerate(self._items, 1):
            pm = self._pm_filled if i <= rating else self._pm_empty
            if isinstance(w, QPushButton):
                w.setIcon(QIcon(pm))
            else:
                w.setPixmap(pm)

    @staticmethod
    def _render_svg(path: str, size: int) -> QPixmap:
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.GlobalColor.transparent)
        if os.path.exists(path):
            ren = QSvgRenderer(path)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            ren.render(p)
            p.end()
        pm.setDevicePixelRatio(2.0)
        return pm


class DesignGroupHeader(QWidget):
    """Заголовок группы тегов с прямой вертикальной полосой и скруглением сверху."""

    toggled = pyqtSignal()

    def __init__(self, title: str, accent_color: str = "#3b82f6", collapsed: bool = False, extra_buttons: Optional[List[QPushButton]] = None, parent=None):
        super().__init__(parent)
        self.accent_color = accent_color
        self.setFixedHeight(28)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 6, 0)
        lay.setSpacing(4)

        b_g = QPushButton(title)
        b_g.setCursor(Qt.CursorShape.PointingHandCursor)
        ic_name = "move-right.svg" if collapsed else "chevron-down.svg"
        b_g.setIcon(AppContext.get_cached_icon(ic_name))
        b_g.setIconSize(QSize(11, 11))
        b_g.setStyleSheet(
            f"text-align: left; background: transparent; border: none; color: {accent_color}; font-weight: 700; font-size: 11.5px; padding: 0;"
        )
        b_g.clicked.connect(self.toggled.emit)
        lay.addWidget(b_g, 1)
        if extra_buttons:
            for btn in extra_buttons:
                lay.addWidget(btn)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        r = 5.0
        path = QPainterPath()
        path.moveTo(0, h)
        path.lineTo(0, r)
        path.quadTo(0, 0, r, 0)
        path.lineTo(w - r, 0)
        path.quadTo(w, 0, w, r)
        path.lineTo(w, h)
        path.closeSubpath()
        p.setClipPath(path)
        p.fillRect(QRectF(0, 0, w, h), QColor("#2d2d32"))
        p.fillRect(QRectF(0, 0, 4.0, h), QColor(self.accent_color))


class DesignSubgroupBox(QWidget):
    """Контейнер подгруппы со скруглённым фоном и прямой пунктирной вертикальной линией."""

    def __init__(self, line_color: str = "#60a5fa", parent=None):
        super().__init__(parent)
        self.line_color = line_color

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 4.0, 4.0)
        p.setClipPath(path)
        p.fillPath(path, QColor(255, 255, 255, 6))
        p.setPen(QPen(QColor(self.line_color), 2.0, Qt.PenStyle.DashLine))
        p.drawLine(1, 0, 1, int(h))


class DesignStatusRow(QFrame):
    """Строка статуса разбора с векторным глазком, точкой и счётчиком."""

    eye_clicked = pyqtSignal()
    solo_clicked = pyqtSignal()

    def __init__(self, dot_color: str, title: str, count: int, visible_on: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("statusRow")
        self.setStyleSheet(
            "QFrame#statusRow { background: #2a2a2d; border-radius: 4px; border: none; }"
            "QFrame#statusRow:hover { background: #37373d; }"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 7, 4)
        lay.setSpacing(6)

        eye = QPushButton()
        eye.setFixedSize(24, 22)
        eye.setCursor(Qt.CursorShape.PointingHandCursor)
        eye.setToolTip("Показать / скрыть статус")
        eye.setIcon(AppContext.get_cached_icon("eye_on.svg" if visible_on else "eye_off.svg"))
        eye.setIconSize(QSize(14, 14))
        eye.setStyleSheet(
            f"QPushButton {{ background: {'rgba(59,130,246,56)' if visible_on else '#1f1f22'}; "
            f"border: 1px solid {'#3b82f6' if visible_on else '#4b4b4b'}; border-radius: 4px; padding: 0; }}"
        )
        eye.clicked.connect(self.eye_clicked.emit)

        dot = QFrame()
        dot.setFixedSize(9, 9)
        dot.setStyleSheet(f"background: {dot_color}; border-radius: 4px; border: none;")

        lbl = QPushButton(title)
        lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        lbl.setStyleSheet("text-align: left; background: transparent; color: #e0e0e0; border: none; font-size: 11.5px; padding: 0;")
        lbl.clicked.connect(self.solo_clicked.emit)

        cnt = QLabel(str(count))
        cnt.setStyleSheet(
            "background: rgba(255,255,255,30); color: #e0e0e0; border-radius: 9px; padding: 1px 6px; font-size: 11px; border: none;"
        )

        lay.addWidget(eye)
        lay.addWidget(dot)
        lay.addWidget(lbl, 1)
        lay.addWidget(cnt)

        if not visible_on:
            eff = QGraphicsOpacityEffect(self)
            eff.setOpacity(0.45)
            self.setGraphicsEffect(eff)


class DesignDateEdit(QDateEdit):
    """Компактный выбор даты с выпадающим календарём и поддержкой пустого значения."""

    _EMPTY_DATE = QDate(1900, 1, 1)

    def __init__(self, placeholder: str = "Дата", parent=None):
        super().__init__(parent)
        self.setCalendarPopup(True)
        self.setDisplayFormat("yyyy-MM-dd")
        self.setMinimumDate(self._EMPTY_DATE)
        self.setSpecialValueText(placeholder)
        self.setDate(self._EMPTY_DATE)
        self.setStyleSheet(DATE_EDIT_QSS)
        cal = self.calendarWidget()
        if cal is not None:
            cal.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.calendarWidget() and event.type() == QEvent.Type.Show:
            if self.date() == self._EMPTY_DATE:
                today = QDate.currentDate()
                obj.setCurrentPage(today.year(), today.month())
        return super().eventFilter(obj, event)

    def iso_value(self) -> str:
        d = self.date()
        return "" if d == self._EMPTY_DATE else d.toString("yyyy-MM-dd")

    def set_iso_value(self, iso: str) -> None:
        self.blockSignals(True)
        if iso:
            parsed = QDate.fromString(iso[:10], "yyyy-MM-dd")
            self.setDate(parsed if parsed.isValid() else self._EMPTY_DATE)
        else:
            self.setDate(self._EMPTY_DATE)
        self.blockSignals(False)
