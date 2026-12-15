"""Виджеты и подсветка #хэштегов для модуля «База знаний»."""

import re
from typing import Any, Callable, Dict, List, Optional

from PyQt6.QtCore import QMimeData, QPoint, QRect, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPixmap, QSyntaxHighlighter, QTextCharFormat
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from modules.knowledge_base.ui_dialogs import format_tag_qss, get_contrast_text_color
from modules.shared.ui_theme import BG_MAIN, BG_PANEL, BORDER_DEFAULT, STYLE_CHECKBOX, TEXT_MUTED, TEXT_PRIMARY

HASHTAG_RE = re.compile(r"#[\w]*[A-Za-zА-Яа-яЁё_][\w]*", re.UNICODE)


def extract_hashtags(text: str) -> List[str]:
    return HASHTAG_RE.findall(text or "")


def middle_elide(name: str, max_len: int = 22) -> str:
    if len(name) <= max_len:
        return name
    dot = name.rfind(".")
    ext = name[dot:] if dot > 0 else ""
    base = name[:dot] if dot > 0 else name
    keep = max(6, max_len - len(ext) - 3)
    left = int(keep * 0.6 + 0.5)
    right = max(1, keep - left)
    return f"{base[:left]}...{base[-right:]}{ext}"


def format_size_short(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024 * 1024:
        return f"{size_bytes / (1024**3):.1f} ГБ"
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024**2):.1f} МБ"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.0f} КБ"
    return f"{size_bytes} Б"


class HashtagHighlighter(QSyntaxHighlighter):
    """Подсвечивает валидные #хэштеги прямо в поле описания файла."""

    def __init__(self, parent_doc):
        super().__init__(parent_doc)
        self.fmt = QTextCharFormat()
        self.fmt.setForeground(QColor("#60a5fa"))
        self.fmt.setBackground(QColor(59, 130, 246, 42))
        self.fmt.setFontWeight(QFont.Weight.Bold)

    def highlightBlock(self, text: str) -> None:
        for m in HASHTAG_RE.finditer(text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt)


class DescTextEdit(QTextEdit):
    """Поле заметки: клик по #хэштегу вне фокуса (или Ctrl+Клик) сразу фильтрует."""

    hashtag_clicked = pyqtSignal(str)
    editing_committed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("Описание и #хэштеги (клик по #хэштегу — фильтр)...")
        self.setMinimumHeight(64)
        self.setMaximumHeight(110)
        self.highlighter = HashtagHighlighter(self.document())
        self.setStyleSheet(
            f"QTextEdit {{ background: {BG_MAIN}; color: {TEXT_PRIMARY}; border: 1px solid {BORDER_DEFAULT}; border-radius: 5px; padding: 6px; }}"
        )

    def mousePressEvent(self, event) -> None:
        was_focused = self.hasFocus()
        cursor = self.cursorForPosition(event.pos())
        pos = cursor.position()
        txt = self.toPlainText()
        clicked_tag = None
        for m in HASHTAG_RE.finditer(txt):
            if m.start() <= pos <= m.end():
                clicked_tag = m.group(0)
                break
        if clicked_tag and (not was_focused or (event.modifiers() & Qt.KeyboardModifier.ControlModifier)):
            event.accept()
            self.hashtag_clicked.emit(clicked_tag)
            return
        super().mousePressEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.editing_committed.emit(self.toPlainText().strip())


class FlowLayout(QLayout):
    """Переносимый layout для многострочной панели фильтров и тегов."""

    def __init__(self, parent=None, margin: int = 0, spacing: int = 5):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        for item in self._items:
            w = item.widget()
            if w is not None and not w.isVisible():
                continue
            sz = item.sizeHint()
            next_x = x + sz.width() + self._spacing
            if next_x - self._spacing > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + self._spacing
                next_x = x + sz.width() + self._spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), sz))
            x = next_x
            line_h = max(line_h, sz.height())
        return y + line_h - rect.y() + m.bottom()


class TagChipWidget(QFrame):
    """Чип тега с крупной иконкой в кружке слева, счётчиком и ПКМ."""

    left_clicked = pyqtSignal(str)
    right_clicked = pyqtSignal(str)

    def __init__(
        self,
        tag_uuid: str,
        name: str,
        icon: str,
        style: str,
        count: Optional[int] = None,
        prefix: str = "",
        selected: bool = False,
        negated: bool = False,
        dimmed: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.tag_uuid = tag_uuid
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(24)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0 if icon else 8, 0, 8, 0)
        lay.setSpacing(5)

        if icon:
            ic_lbl = QLabel(icon)
            ic_lbl.setFixedSize(24, 24)
            ic_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ic_lbl.setStyleSheet(
                "background: rgba(0, 0, 0, 85); border-radius: 12px; font-size: 14px; border: none; color: #fff;"
            )
            lay.addWidget(ic_lbl)

        txt = f"{prefix}{name}"
        if count is not None:
            txt += f" ({count})"
        fg_col = "#ffffff" if negated else get_contrast_text_color(style)
        lbl = QLabel(txt)
        lbl.setStyleSheet(f"background: transparent; border: none; color: {fg_col}; font-size: 11.5px; font-weight: 600;")
        lay.addWidget(lbl)

        if negated:
            self.setStyleSheet(
                "QFrame { background: rgba(185,28,28,70); border: 1.5px solid #ef4444; border-radius: 12px; }"
            )
        else:
            extra = "border: 2px solid #ffffff;" if selected else ""
            self.setStyleSheet(f"QFrame {{ {format_tag_qss(style, radius=12, extra=extra)} }}")
        if dimmed:
            self.setWindowOpacity(0.35)
            lbl.setStyleSheet("background: transparent; border: none; color: #9ca3af; font-size: 11.5px;")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.left_clicked.emit(self.tag_uuid)
        elif event.button() == Qt.MouseButton.RightButton:
            self.right_clicked.emit(self.tag_uuid)
        event.accept()


class TagsOverflowPopover(QFrame):
    """Закрепляемая интерактивная панель всех тегов карточки (открывается по `...`)."""

    tag_clicked = pyqtSignal(str)
    hashtag_clicked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setFixedWidth(290)
        self.setStyleSheet(
            f"QFrame {{ background: #232328; border: 1px solid #3b82f6; border-radius: 8px; padding: 6px; }}"
        )
        self.main_lay = QVBoxLayout(self)
        self.main_lay.setContentsMargins(6, 6, 6, 6)
        self.main_lay.setSpacing(6)

    def populate(
        self,
        tag_objs: List[Dict[str, Any]],
        hashtags: List[str],
        selected_tags: set,
        selected_hashtags: set,
    ) -> None:
        while self.main_lay.count():
            it = self.main_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                while it.layout().count():
                    sub = it.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()

        hdr = QHBoxLayout()
        lbl = QLabel("Все теги (клик — в фильтр)")
        lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; border: none;")
        btn_x = QPushButton("✕")
        btn_x.setFixedSize(22, 20)
        btn_x.setStyleSheet("background: #333; color: #eee; border: 1px solid #555; border-radius: 4px; padding: 0;")
        btn_x.clicked.connect(self.hide)
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(btn_x)
        self.main_lay.addLayout(hdr)

        wrap = QWidget()
        flow = FlowLayout(wrap, margin=0, spacing=4)
        for t in tag_objs:
            chip = TagChipWidget(
                t["uuid"], t["name"], t.get("icon", ""), t.get("style", "background:#2563eb"),
                selected=t["uuid"] in selected_tags,
            )
            chip.left_clicked.connect(self.tag_clicked.emit)
            flow.addWidget(chip)
        for h in hashtags:
            b = QPushButton(h)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            act = h in selected_hashtags
            b.setStyleSheet(
                f"background: {'#2563eb' if act else 'transparent'}; color: {'#fff' if act else '#93c5fd'}; "
                f"border: 1px solid #60a5fa; border-radius: 9px; padding: 2px 7px; font-size: 11px;"
            )
            b.clicked.connect(lambda _=False, ht=h: self.hashtag_clicked.emit(ht))
            flow.addWidget(b)
        self.main_lay.addWidget(wrap)


class KBFileCardWidget(QFrame):
    """Карточка файла в сетке в едином стиле с Сортировщиком."""

    clicked = pyqtSignal(str, object)
    double_clicked = pyqtSignal(str)
    check_toggled = pyqtSignal(str)
    context_requested = pyqtSignal(str, QPoint)
    exclude_requested = pyqtSignal(str)
    overflow_clicked = pyqtSignal(str, QPoint)
    hashtag_clicked = pyqtSignal(str)
    hover_entered = pyqtSignal(str, QPoint)
    hover_left = pyqtSignal()

    def __init__(
        self,
        file_rec: Dict[str, Any],
        tags_map: Dict[str, Dict[str, Any]],
        is_active: bool,
        is_checked: bool,
        in_intake_mode: bool,
        parent=None,
    ):
        super().__init__(parent)
        self.file_uuid = file_rec["uuid"]
        self.setFixedSize(192, 212)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        is_missing = file_rec.get("status") == "missing"
        border_col = "#22c55e" if is_checked else ("#3b82f6" if is_active else ("#6b7280" if is_missing else "#3c3c42"))
        border_style = "dashed" if (is_missing and not is_active and not is_checked) else "solid"
        self.setStyleSheet(
            f"KBFileCardWidget {{ background: {'#232327' if is_missing else '#2d2d30'}; "
            f"border: 2px {border_style} {border_col}; border-radius: 8px; }}"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 6)
        lay.setSpacing(4)

        # Превью
        thumb = QLabel()
        thumb.setFixedSize(180, 108)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet("background: #141416; border-radius: 5px; border: none;")
        if file_rec.get("thumbnail_blob"):
            pm = QPixmap()
            pm.loadFromData(file_rec["thumbnail_blob"])
            thumb.setPixmap(pm.scaled(180, 108, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
        else:
            thumb.setText(file_rec.get("ext", "").upper().lstrip(".") or "FILE")
            thumb.setStyleSheet("background: #1a1b20; color: #93c5fd; font-weight: bold; font-size: 16px; border-radius: 5px;")
        lay.addWidget(thumb)

        # Бейджи поверх превью (как в Сортировщике)
        st_color = "#f97316" if is_missing else ("#22c55e" if file_rec.get("tags") else "#eab308")
        dot = QLabel(thumb)
        dot.setFixedSize(10, 10)
        dot.move(6, 6)
        dot.setStyleSheet(f"background: {st_color}; border: 1px solid #111; border-radius: 5px;")

        if is_missing:
            ph = QLabel("👻 В БД", thumb)
            ph.move(20, 4)
            ph.setStyleSheet("background: rgba(17,24,39,220); color: #fdba74; border: 1px solid #f97316; font-size: 9.5px; padding: 1px 4px; border-radius: 3px;")

        lbl_size = QLabel(format_size_short(int(file_rec.get("size", 0))), thumb)
        lbl_size.adjustSize()
        lbl_size.move(180 - lbl_size.width() - 28, 5)
        lbl_size.setStyleSheet("background: rgba(0,0,0,190); color: #e5e7eb; font-size: 9.5px; padding: 1px 4px; border-radius: 3px; border: none;")

        self.chk = QCheckBox(thumb)
        self.chk.setChecked(is_checked)
        self.chk.setFixedSize(16, 16)
        self.chk.move(160, 5)
        self.chk.setStyleSheet(
            STYLE_CHECKBOX
            + "QCheckBox { background: transparent; padding: 0; margin: 0; } "
            + "QCheckBox::indicator { width: 14px; height: 14px; border: 1.5px solid #9ca3af; background: rgba(17,17,17,210); }"
        )
        self.chk.clicked.connect(lambda: self.check_toggled.emit(self.file_uuid))

        ext_txt = (file_rec.get("ext") or "").lstrip(".").upper()
        if ext_txt:
            lbl_ext = QLabel(ext_txt, thumb)
            lbl_ext.adjustSize()
            lbl_ext.move(180 - lbl_ext.width() - 6, 108 - lbl_ext.height() - 5)
            lbl_ext.setStyleSheet("background: rgba(30,41,59,220); color: #93c5fd; font-size: 9px; font-weight: bold; padding: 1px 4px; border-radius: 3px; border: none;")

        # Имя
        lbl_name = QLabel(middle_elide(file_rec.get("file_name", ""), 23))
        lbl_name.setToolTip(file_rec.get("file_name", ""))
        lbl_name.setStyleSheet("color: #f3f4f6; font-size: 11.5px; font-weight: 600; background: transparent; border: none;")
        lay.addWidget(lbl_name)

        # Мета: звёзды + дата события
        meta = QHBoxLayout()
        meta.setContentsMargins(0, 0, 0, 0)
        r = int(file_rec.get("rating", 0) or 0)
        lbl_star = QLabel("★" * r if r else "☆")
        lbl_star.setStyleSheet("color: #f59e0b; font-size: 10.5px; background: transparent; border: none;")
        meta.addWidget(lbl_star)
        meta.addStretch()
        ev_parts = [file_rec.get("event_year", ""), file_rec.get("event_month", ""), file_rec.get("event_day", "")]
        ev_str = "-".join(p for p in ev_parts if p)
        if ev_str:
            lbl_dt = QLabel(f"📅 {ev_str}")
            lbl_dt.setStyleSheet("color: #9ca3af; font-size: 10px; background: transparent; border: none;")
            meta.addWidget(lbl_dt)
        lay.addLayout(meta)

        # Нижняя строка тегов (макс 2 тега + `...`)
        tags_row = QHBoxLayout()
        tags_row.setContentsMargins(0, 0, 0, 0)
        tags_row.setSpacing(3)
        t_ids = file_rec.get("tags", [])
        htags = extract_hashtags(file_rec.get("description", ""))
        shown = 0
        for tid in t_ids:
            if shown >= 2:
                break
            t = tags_map.get(tid)
            if not t:
                continue
            ic = f"{t['icon']} " if t.get("icon") else ""
            max_ch = 8 if ic else 11
            short_n = t["name"] if len(t["name"]) <= max_ch else (t["name"][: max_ch - 1] + "…")
            chip = QLabel(f"{ic}{short_n}")
            chip.setToolTip(t["name"])
            chip.setStyleSheet(format_tag_qss(t.get("style", ""), radius=8, extra="padding: 1px 5px; font-size: 10px; font-weight: 600;"))
            tags_row.addWidget(chip)
            shown += 1
        if shown == 0 and htags:
            hb = QLabel(htags[0])
            hb.setStyleSheet("color: #60a5fa; background: rgba(59,130,246,35); border-radius: 6px; padding: 1px 5px; font-size: 10px; border: none;")
            tags_row.addWidget(hb)
            shown += 1
        total_items = len(t_ids) + len(htags)
        if total_items > shown:
            btn_more = QPushButton("...")
            btn_more.setFixedSize(24, 18)
            btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_more.setStyleSheet("background: #3f3f46; color: #e4e4e7; border: 1px solid #52525b; border-radius: 8px; font-size: 10px; font-weight: bold; padding: 0;")
            btn_more.clicked.connect(lambda: self.overflow_clicked.emit(self.file_uuid, btn_more.mapToGlobal(QPoint(0, btn_more.height()))))
            tags_row.addWidget(btn_more)
        elif shown == 0:
            empty = QLabel("Без тегов")
            empty.setStyleSheet("color: #666; font-size: 10px; background: transparent; border: none;")
            tags_row.addWidget(empty)
        tags_row.addStretch()

        if in_intake_mode:
            btn_rem = QPushButton("−")
            btn_rem.setFixedSize(18, 18)
            btn_rem.setToolTip("Исключить из разбора")
            btn_rem.setStyleSheet("background: #eab308; color: #111; font-weight: 900; border: none; border-radius: 4px; padding: 0;")
            btn_rem.clicked.connect(lambda: self.exclude_requested.emit(self.file_uuid))
            tags_row.addWidget(btn_rem)
        lay.addLayout(tags_row)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.file_uuid, event.modifiers())
        elif event.button() == Qt.MouseButton.RightButton:
            self.context_requested.emit(self.file_uuid, event.globalPosition().toPoint())
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.file_uuid)

    def enterEvent(self, event) -> None:
        self.hover_entered.emit(self.file_uuid, self.mapToGlobal(QPoint(self.width() + 8, 0)))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hover_left.emit()
        super().leaveEvent(event)


class QuickPreviewPopup(QFrame):
    """Окно быстрого просмотра при наведении (вкл/выкл по F1)."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.ToolTip)
        self.setStyleSheet(f"QFrame {{ background: #18181b; border: 2px solid #3b82f6; border-radius: 8px; padding: 6px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.lbl_img = QLabel()
        self.lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_img.setStyleSheet("background: #111; border: none;")
        self.lbl_caption = QLabel()
        self.lbl_caption.setStyleSheet("color: #e5e7eb; font-size: 11px; border: none; background: transparent;")
        lay.addWidget(self.lbl_img, 1)
        lay.addWidget(self.lbl_caption)

    def show_file(self, file_rec: Dict[str, Any], pos: QPoint, width: int = 380, height: int = 280) -> None:
        self.resize(width, height)
        if file_rec.get("thumbnail_blob"):
            pm = QPixmap()
            pm.loadFromData(file_rec["thumbnail_blob"])
            self.lbl_img.setPixmap(pm.scaled(width - 20, height - 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.lbl_img.setText(file_rec.get("file_name", ""))
        self.lbl_caption.setText(f"{middle_elide(file_rec.get('file_name', ''), 36)}  •  {format_size_short(int(file_rec.get('size', 0)))}")
        self.move(pos)
        self.show()


def copy_file_to_clipboard(path: str) -> bool:
    """Копирует файл в буфер обмена Windows (для Ctrl+V в Telegram/Проводник)."""
    if not path:
        return False
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    QApplication.clipboard().setMimeData(mime)
    return True
