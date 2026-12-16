"""Кастомные тёмные диалоги модуля «База знаний» (без системных белых окон)."""

import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from modules.shared.ui_components import StyledComboBox
from modules.shared.kb_design_system import (
    CHECKBOX_QSS,
    DesignTagChip,
    format_tag_qss,
    get_contrast_text_color,
    parse_style_colors,
)
from modules.shared.ui_theme import BG_MAIN, BG_PANEL, BORDER_DEFAULT, TEXT_MUTED, TEXT_PRIMARY
from utils_common import reveal_in_explorer
from utils_io import safe_path_exists

ICON_GROUPS: Dict[str, List[str]] = {
    "Природа и погода": ["🌞", "🌈", "🌊", "🌋", "🌲", "🌴", "🌸", "🌻", "🍁", "🍀", "🔥", "💧", "🌙", "🌟", "⛄", "🌍"],
    "Люди и семья": ["👩", "👨", "👧", "👦", "👶", "👵", "👴", "💑", "👪", "🧑", "💃", "🕺", "🙋", "🤝", "👀", "🧠"],
    "Животные": ["🐱", "🐶", "🦜", "🦊", "🐼", "🦁", "🐸", "🦋", "🐬", "🦉", "🐝", "🐢", "🦄", "🐴", "🐧", "🐙"],
    "Эмоции и мемы": ["😂", "🤣", "😍", "😎", "🥳", "🤯", "😱", "🤔", "😴", "😈", "🤡", "💥", "💯", "💢", "💬", "🎭"],
    "Еда и напитки": ["🎂", "🍖", "🍕", "🍔", "🍟", "🍣", "🍎", "🍓", "🍉", "🍩", "☕", "🍷", "🍺", "🥂", "🍦", "🍿"],
    "Места и поездки": ["🏖", "🏙", "🏡", "🏰", "🎡", "🚗", "🚂", "🚀", "🚢", "🗺", "🧭", "⛺", "🏟", "🗼", "🗽", "🌉"],
    "Праздники и хобби": ["🎉", "🎁", "🎄", "🎈", "🎆", "🎵", "🎸", "🎮", "🎨", "📸", "🎬", "🏆", "🥇", "🎯", "🎲", "📚"],
    "Техника и работа": ["💻", "📱", "🖥", "⌨", "🎧", "🎤", "🔧", "💡", "🔑", "📁", "📌", "📎", "🔒", "💎", "💰", "🛠"],
}

_DIALOG_QSS = f"""
QDialog {{ background-color: {BG_PANEL}; color: {TEXT_PRIMARY}; }}
QLabel {{ color: {TEXT_PRIMARY}; background: transparent; border: none; }}
QLineEdit, QTextEdit, QSpinBox {{
    background-color: {BG_MAIN}; color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_DEFAULT}; border-radius: 5px; padding: 5px 8px;
}}
QLineEdit:focus, QTextEdit:focus, QSpinBox:focus {{ border-color: #3b82f6; }}
QSpinBox::up-button, QSpinBox::down-button {{
    background: #2f2f35; border: none; width: 16px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: #3b82f6; }}
QPushButton {{
    background-color: #333338; color: {TEXT_PRIMARY};
    border: 1px solid #4b4b52; border-radius: 5px; padding: 5px 12px;
}}
QPushButton:hover {{ background-color: #404046; }}
QPushButton#btnPrimary {{ background-color: #2563eb; border-color: #3b82f6; color: #fff; font-weight: bold; }}
QPushButton#btnPrimary:hover {{ background-color: #1d4ed8; }}
QPushButton#btnDanger {{ background-color: #b91c1c; border-color: #ef4444; color: #fff; font-weight: bold; }}
QPushButton#btnDanger:hover {{ background-color: #991b1b; }}
"""


class DarkPromptDialog(QDialog):
    """Тёмное диалоговое окно ввода строки (замена QInputDialog)."""

    def __init__(self, title: str, label: str, value: str = "", placeholder: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.setStyleSheet(_DIALOG_QSS)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lbl = QLabel(label)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        self.inp = QLineEdit(value)
        self.inp.setPlaceholderText(placeholder)
        self.inp.selectAll()
        lay.addWidget(self.inp)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("Сохранить")
        btn_ok.setObjectName("btnPrimary")
        btn_ok.clicked.connect(self._on_accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)
        self.inp.returnPressed.connect(self._on_accept)

    def _on_accept(self) -> None:
        if self.inp.text().strip():
            self.accept()

    def value_text(self) -> str:
        return self.inp.text().strip()


class DarkConfirmDialog(QDialog):
    """Тёмное окно подтверждения с опциональным визуальным превью."""

    def __init__(
        self,
        title: str,
        message: str,
        ok_text: str = "Подтвердить",
        danger: bool = False,
        preview_widget: Optional[QWidget] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.setStyleSheet(_DIALOG_QSS)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lbl = QLabel(message)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        if preview_widget is not None:
            frame = QFrame()
            frame.setStyleSheet(f"QFrame {{ background: {BG_MAIN}; border: 1px solid {BORDER_DEFAULT}; border-radius: 6px; padding: 8px; }}")
            fl = QVBoxLayout(frame)
            fl.addWidget(preview_widget)
            lay.addWidget(frame)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton(ok_text)
        btn_ok.setObjectName("btnDanger" if danger else "btnPrimary")
        btn_ok.clicked.connect(self.accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)


class EntityBuilderDialog(QDialog):
    """Единый конструктор создания/редактирования тега, группы и подгруппы."""

    def __init__(
        self,
        kind: str,
        name: str = "",
        icon: str = "",
        style_or_color: str = "#2563eb",
        is_edit: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.kind = kind
        titles = {
            "tag": "Редактировать тег" if is_edit else "Новый тег",
            "group": "Редактировать группу" if is_edit else "Новая группа тегов",
            "subgroup": "Редактировать подгруппу" if is_edit else "Новая подгруппа",
        }
        self.setWindowTitle(titles.get(kind, "Конструктор"))
        self.setMinimumWidth(500)
        self.setStyleSheet(_DIALOG_QSS)

        c1, c2, use_grad, grad_dir = parse_style_colors(style_or_color)
        if kind == "tag" and icon:
            name = f"{icon} {name}".strip()
            icon = ""
        self.selected_icon = icon
        self.color1 = c1
        self.color2 = c2
        self.use_grad = use_grad if kind == "tag" else False
        self.grad_dir = grad_dir

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        prev_row = QHBoxLayout()
        prev_row.addWidget(QLabel("Предпросмотр:"))
        self.preview_wrap = QWidget()
        self.preview_lay = QHBoxLayout(self.preview_wrap)
        self.preview_lay.setContentsMargins(0, 0, 0, 0)
        self.preview_lay.setSpacing(0)
        prev_row.addWidget(self.preview_wrap)
        prev_row.addStretch()
        if kind != "tag":
            btn_no_icon = QPushButton("Убрать иконку")
            btn_no_icon.clicked.connect(self._clear_icon)
            prev_row.addWidget(btn_no_icon)
        lay.addLayout(prev_row)

        self.inp_name = QLineEdit(name)
        self.inp_name.setPlaceholderText("Введите название (эмодзи вставляется в позицию курсора)..." if kind == "tag" else "Введите название...")
        self.inp_name.textChanged.connect(self._refresh_preview)
        lay.addWidget(self.inp_name)

        self.cb_icon_group = StyledComboBox()
        for grp in ICON_GROUPS.keys():
            self.cb_icon_group.addItem(grp, grp)
        self.cb_icon_group.currentIndexChanged.connect(self._rebuild_icons)
        lay.addWidget(self.cb_icon_group)

        self.icon_grid_wrap = QWidget()
        self.icon_grid = QGridLayout(self.icon_grid_wrap)
        self.icon_grid.setContentsMargins(4, 4, 4, 4)
        self.icon_grid.setSpacing(4)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(120)
        scroll.setStyleSheet(f"QScrollArea {{ background: {BG_MAIN}; border: 1px solid {BORDER_DEFAULT}; border-radius: 6px; }}")
        scroll.setWidget(self.icon_grid_wrap)
        lay.addWidget(scroll)

        color_row = QHBoxLayout()
        self.btn_c1 = QPushButton("Цвет 1" if kind == "tag" else "Цвет текста / акцента")
        self.btn_c1.clicked.connect(lambda: self._pick_color(1))
        color_row.addWidget(self.btn_c1)

        if kind == "tag":
            self.chk_grad = QCheckBox("Градиент")
            self.chk_grad.setStyleSheet(CHECKBOX_QSS)
            self.chk_grad.setChecked(self.use_grad)
            self.chk_grad.stateChanged.connect(self._on_grad_toggle)
            color_row.addWidget(self.chk_grad)

            self.btn_c2 = QPushButton("Цвет 2")
            self.btn_c2.clicked.connect(lambda: self._pick_color(2))
            color_row.addWidget(self.btn_c2)

            self.cb_dir = StyledComboBox()
            self.cb_dir.addItem("Слева → направо", "90deg")
            self.cb_dir.addItem("Сверху → вниз", "180deg")
            self.cb_dir.addItem("По диагонали", "135deg")
            idx = self.cb_dir.findData(self.grad_dir)
            if idx >= 0:
                self.cb_dir.setCurrentIndex(idx)
            self.cb_dir.currentIndexChanged.connect(self._on_dir_changed)
            color_row.addWidget(self.cb_dir)

        color_row.addStretch()
        lay.addLayout(color_row)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Сохранить")
        btn_save.setObjectName("btnPrimary")
        btn_save.clicked.connect(self._on_save)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)

        self._rebuild_icons()
        self._sync_grad_controls()
        self._refresh_preview()

    def _rebuild_icons(self) -> None:
        while self.icon_grid.count():
            item = self.icon_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        grp = self.cb_icon_group.currentData() or list(ICON_GROUPS.keys())[0]
        icons = ICON_GROUPS.get(grp, [])
        for idx, ic in enumerate(icons):
            btn = QPushButton(ic)
            btn.setFixedSize(32, 32)
            btn.setStyleSheet("font-size: 16px; padding: 0px;")
            btn.clicked.connect(lambda _=False, ch=ic: self._set_icon(ch))
            self.icon_grid.addWidget(btn, idx // 8, idx % 8)

    def _set_icon(self, ch: str) -> None:
        if self.kind == "tag":
            self.inp_name.insert(ch)
            self.inp_name.setFocus()
        else:
            self.selected_icon = ch
        self._refresh_preview()

    def _clear_icon(self) -> None:
        self.selected_icon = ""
        self._refresh_preview()

    def _pick_color(self, slot: int) -> None:
        cur = QColor(self.color1 if slot == 1 else self.color2)
        chosen = QColorDialog.getColor(cur, self, "Выберите цвет")
        if chosen.isValid():
            if slot == 1:
                self.color1 = chosen.name()
            else:
                self.color2 = chosen.name()
            self._refresh_preview()

    def _on_grad_toggle(self) -> None:
        self.use_grad = self.chk_grad.isChecked()
        self._sync_grad_controls()
        self._refresh_preview()

    def _on_dir_changed(self) -> None:
        self.grad_dir = self.cb_dir.currentData() or "90deg"
        self._refresh_preview()

    def _sync_grad_controls(self) -> None:
        if self.kind == "tag":
            self.btn_c2.setVisible(self.use_grad)
            self.cb_dir.setVisible(self.use_grad)

    def build_style(self) -> str:
        if self.kind != "tag":
            return self.color1
        if self.use_grad:
            return f"background:linear-gradient({self.grad_dir},{self.color1},{self.color2})"
        return f"background:{self.color1}"

    def _refresh_preview(self) -> None:
        while self.preview_lay.count():
            it = self.preview_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        txt = self.inp_name.text().strip() or "Название"
        if self.kind == "tag":
            chip = DesignTagChip("prev", txt, self.selected_icon, self.build_style())
            self.preview_lay.addWidget(chip)
        else:
            ic = f"{self.selected_icon}  " if self.selected_icon else ""
            lbl = QLabel(f"{ic}{txt}")
            lbl.setStyleSheet(
                f"color: {self.color1}; border-left: 4px solid {self.color1}; padding-left: 8px; font-weight: bold; font-size: 13px;"
            )
            self.preview_lay.addWidget(lbl)

        fg1 = get_contrast_text_color(self.color1)
        self.btn_c1.setStyleSheet(
            f"QPushButton {{ background: {self.color1}; color: {fg1}; border: 1px solid rgba(255,255,255,90); border-radius: 5px; padding: 5px 12px; font-weight: 600; }}"
        )
        if self.kind == "tag":
            fg2 = get_contrast_text_color(self.color2)
            self.btn_c2.setStyleSheet(
                f"QPushButton {{ background: {self.color2}; color: {fg2}; border: 1px solid rgba(255,255,255,90); border-radius: 5px; padding: 5px 12px; font-weight: 600; }}"
            )

    def _on_save(self) -> None:
        if self.inp_name.text().strip():
            self.accept()


class DatabaseEditorDialog(QDialog):
    """Редактор текущей `.mkdb`: описание, `pc_roots`, паспорта файлов и удаление записей."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Редактор базы знаний (.mkdb)")
        self.resize(860, 560)
        self.setStyleSheet(_DIALOG_QSS)

        lay = QVBoxLayout(self)
        meta = self.db.get_meta()
        lbl_ver = QLabel(
            f"Файл: {os.path.basename(self.db.db_path)}  •  Схема v{meta.get('schema_version', '1')}  •  ПО {meta.get('app_version', '')}"
        )
        lbl_ver.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11.5px;")
        lay.addWidget(lbl_ver)

        lay.addWidget(QLabel("Где хранятся оригиналы (заметка о базе):"))
        self.txt_desc = QTextEdit(meta.get("description", ""))
        self.txt_desc.setFixedHeight(56)
        self.txt_desc.setPlaceholderText("Например: Домашний HDD D:\\Фото + Облако Mail.ru...")
        lay.addWidget(self.txt_desc)

        pc_roots = self.db.get_all_pc_roots()
        roots_text = "  |  ".join(f"{r['pc_alias']}: {', '.join(r['roots']) or '—'}" for r in pc_roots)
        lbl_roots = QLabel(f"Сохранённые пути ПК (до 5 последних): {roots_text}")
        lbl_roots.setWordWrap(True)
        lbl_roots.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px;")
        lay.addWidget(lbl_roots)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Превью", "Файл / Статус", "Паспорт", "Вес в БД", "Размер", "Путь на ПК", ""])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(6, 36)
        self.table.setStyleSheet(
            f"QTableWidget {{ background: {BG_MAIN}; color: {TEXT_PRIMARY}; gridline-color: {BORDER_DEFAULT}; }}"
        )
        self._load_rows()
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_close = QPushButton("Сохранить и закрыть")
        btn_close.setObjectName("btnPrimary")
        btn_close.clicked.connect(self._save_and_close)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

    def _load_rows(self) -> None:
        files = self.db.get_all_files()
        self.table.setRowCount(len(files))
        for row, f in enumerate(files):
            self.table.setRowHeight(row, 40)
            lbl_img = QLabel()
            lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if f.get("thumbnail_blob"):
                pm = QPixmap()
                pm.loadFromData(f["thumbnail_blob"])
                lbl_img.setPixmap(pm.scaled(52, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                lbl_img.setText("—")
            self.table.setCellWidget(row, 0, lbl_img)
            st = "Не найден" if f["status"] == "missing" else "Активен"
            self.table.setItem(row, 1, QTableWidgetItem(f"{f['file_name']} ({st})"))
            passport = []
            if f.get("md5"):
                passport.append("MD5")
            if f.get("thumbnail_blob"):
                passport.append("Превью")
            if f.get("width"):
                passport.append(f"{f['width']}×{f['height']}")
            self.table.setItem(row, 2, QTableWidgetItem(", ".join(passport) or "Размер"))

            blob_len = len(f.get("thumbnail_blob") or b"")
            txt_len = sum(
                len(str(f.get(k) or "").encode("utf-8"))
                for k in ("uuid", "md5", "fast_hash", "file_name", "ext", "description", "full_path", "last_seen_pc")
            )
            db_bytes = blob_len + txt_len + 64
            db_weight = f"{db_bytes / 1024:.1f} КБ" if db_bytes >= 1024 else f"{db_bytes} Б"
            self.table.setItem(row, 3, QTableWidgetItem(db_weight))

            mb = f"{f['size'] / (1024 * 1024):.1f} МБ" if f["size"] else "0"
            self.table.setItem(row, 4, QTableWidgetItem(mb))
            fp = f.get("full_path") or ""
            self.table.setItem(row, 5, QTableWidgetItem(fp or "—"))

            btn_dir = QPushButton("📂")
            btn_dir.setFixedSize(28, 26)
            btn_dir.setToolTip("Показать файл в папке")
            btn_dir.setEnabled(bool(fp and safe_path_exists(fp)))
            btn_dir.clicked.connect(lambda _=False, path=fp: reveal_in_explorer(path))
            self.table.setCellWidget(row, 6, btn_dir)

    def _save_and_close(self) -> None:
        self.db.set_meta_value("description", self.txt_desc.toPlainText().strip())
        self.accept()


class RelinkMissingDialog(QDialog):
    """Окно подтверждения перепривязки потерянных записей к найденным кандидатам."""

    def __init__(self, db, candidates: List[Dict[str, Any]], parent=None):
        super().__init__(parent)
        self.db = db
        self.candidates = candidates
        self.setWindowTitle("Перепривязка потерянных записей (👻)")
        self.resize(780, 420)
        self.setStyleSheet(_DIALOG_QSS)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Найдено возможных совпадений на диске: {len(candidates)}"))
        self.table = QTableWidget(len(candidates), 4)
        self.table.setHorizontalHeaderLabels(["Запись в БД", "Найденный файл на ПК", "Причина", "Действие"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setStyleSheet(f"QTableWidget {{ background: {BG_MAIN}; color: {TEXT_PRIMARY}; }}")
        for idx, c in enumerate(candidates):
            f = c["file"]
            self.table.setItem(idx, 0, QTableWidgetItem(f["file_name"]))
            self.table.setItem(idx, 1, QTableWidgetItem(c["candidate_path"]))
            self.table.setItem(idx, 2, QTableWidgetItem(c["reason"]))
            btn = QPushButton("✓ Связать")
            btn.setObjectName("btnPrimary")
            btn.clicked.connect(lambda _=False, r=idx, rec=c: self._link_one(r, rec))
            self.table.setCellWidget(idx, 3, btn)
        lay.addWidget(self.table, 1)

        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.accept)
        lay.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)

    def _link_one(self, row: int, rec: Dict[str, Any]) -> None:
        self.db.update_file_location(rec["file"]["uuid"], rec["candidate_path"])
        btn = self.table.cellWidget(row, 3)
        if btn:
            btn.setText("Связано")
            btn.setEnabled(False)


class QuickPreviewSettingsDialog(QDialog):
    """Настройка размера окна быстрого просмотра (F1) в стиле Media Keeper."""

    def __init__(self, width: int, height: int, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QSlider

        self.setWindowTitle("Настройка быстрого просмотра (F1)")
        self.setMinimumWidth(380)
        self.setStyleSheet(_DIALOG_QSS)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        sl_qss = (
            "QSlider::groove:horizontal { height: 4px; background: #35353a; border-radius: 2px; }"
            "QSlider::sub-page:horizontal { background: #3b82f6; border-radius: 2px; }"
            "QSlider::handle:horizontal { background: #fff; border: 2px solid #3b82f6; width: 10px; height: 10px; margin: -5px 0; border-radius: 7px; }"
        )

        self.sp_w = QSpinBox()
        self.sp_w.setRange(260, 1200)
        self.sp_w.setSuffix(" px")
        self.sp_w.setValue(width)
        self.sl_w = QSlider(Qt.Orientation.Horizontal)
        self.sl_w.setRange(260, 1200)
        self.sl_w.setValue(width)
        self.sl_w.setStyleSheet(sl_qss)
        self.sl_w.valueChanged.connect(self.sp_w.setValue)
        self.sp_w.valueChanged.connect(self.sl_w.setValue)

        self.sp_h = QSpinBox()
        self.sp_h.setRange(200, 900)
        self.sp_h.setSuffix(" px")
        self.sp_h.setValue(height)
        self.sl_h = QSlider(Qt.Orientation.Horizontal)
        self.sl_h.setRange(200, 900)
        self.sl_h.setValue(height)
        self.sl_h.setStyleSheet(sl_qss)
        self.sl_h.valueChanged.connect(self.sp_h.setValue)
        self.sp_h.valueChanged.connect(self.sl_h.setValue)

        rw = QHBoxLayout()
        rw.addWidget(QLabel("Ширина окна:"))
        rw.addStretch()
        rw.addWidget(self.sp_w)
        lay.addLayout(rw)
        lay.addWidget(self.sl_w)

        rh = QHBoxLayout()
        rh.addWidget(QLabel("Высота окна:"))
        rh.addStretch()
        rh.addWidget(self.sp_h)
        lay.addLayout(rh)

        btns = QHBoxLayout()
        b_def = QPushButton("Сброс (640×520)")
        b_def.clicked.connect(lambda: (self.sp_w.setValue(640), self.sp_h.setValue(520)))
        btns.addWidget(b_def)
        btns.addStretch()
        b_ok = QPushButton("Сохранить")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_ok)
        lay.addLayout(btns)


class ExtFilterDialog(QDialog):
    """Выбор конкретных расширений файлов."""

    def __init__(self, all_exts: List[str], active_exts: Set[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Фильтр по расширениям")
        self.setMinimumWidth(320)
        self.setStyleSheet(_DIALOG_QSS)
        lay = QVBoxLayout(self)
        self.checks: Dict[str, QCheckBox] = {}
        for ext in sorted(all_exts):
            cb = QCheckBox(ext or "(без расширения)")
            cb.setChecked(ext in active_exts)
            self.checks[ext] = cb
            lay.addWidget(cb)
        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("Применить")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_ok)
        lay.addLayout(btns)

    def selected_exts(self) -> Set[str]:
        return {ext for ext, cb in self.checks.items() if cb.isChecked()}


class ActionLogDialog(QDialog):
    """Журнал действий в текущей базе знаний."""

    def __init__(self, logs: List[Dict[str, Any]], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Журнал действий")
        self.resize(620, 400)
        self.setStyleSheet(_DIALOG_QSS)
        lay = QVBoxLayout(self)
        tbl = QTableWidget(len(logs), 3)
        tbl.setHorizontalHeaderLabels(["Время", "Тип", "Описание"])
        tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tbl.setStyleSheet(f"QTableWidget {{ background: {BG_MAIN}; color: {TEXT_PRIMARY}; }}")
        for i, row in enumerate(logs):
            tbl.setItem(i, 0, QTableWidgetItem(row.get("timestamp", "")))
            tbl.setItem(i, 1, QTableWidgetItem(row.get("action_type", "")))
            tbl.setItem(i, 2, QTableWidgetItem(row.get("summary", "")))
        lay.addWidget(tbl, 1)
        b_close = QPushButton("Закрыть")
        b_close.clicked.connect(self.accept)
        lay.addWidget(b_close, alignment=Qt.AlignmentFlag.AlignRight)
