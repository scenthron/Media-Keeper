"""Диалог массового переименования группы файлов в Сортировщике."""

import os
from typing import Dict, List, Set, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.shared.ui_components import StyledComboBox
from utils_io import ensure_long_path, safe_path_exists

MAX_BATCH_RENAME_FILES = 999
_FORBIDDEN_CHARS = set(r'\/:*?"<>|')


class BatchRenameDialog(QDialog):
    """Форма настройки и предпросмотра массового переименования с индексацией."""

    def __init__(self, file_paths: List[str], parent: QWidget = None) -> None:
        if not isinstance(parent, QWidget):
            parent = None
        super().__init__(parent)
        self.file_paths: List[str] = list(file_paths)
        self.target_paths: Dict[str, str] = {}
        self.has_errors: bool = False

        self.setWindowTitle(f"Массовое переименование ({len(self.file_paths)} шт.)")
        self.setMinimumSize(640, 480)
        self.resize(700, 520)
        self.setStyleSheet(
            "QDialog { background-color: #18181b; color: #e5e7eb; } "
            "QLabel { color: #d1d5db; background: transparent; border: none; } "
            "QLineEdit, QSpinBox { background-color: #1f1f25; color: #f3f4f6; border: 1px solid #383842; "
            "border-radius: 6px; padding: 6px 10px; font-size: 12.5px; } "
            "QLineEdit:focus, QSpinBox:focus { border-color: #3b82f6; } "
            "QCheckBox { color: #d1d5db; spacing: 6px; font-size: 12px; } "
            "QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #4b5563; background: #1f1f25; } "
            "QCheckBox::indicator:checked { background: #2563eb; border-color: #3b82f6; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Шапка
        hdr = QHBoxLayout()
        lbl_title = QLabel(f"Массовое переименование файлов")
        lbl_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #ffffff;")
        lbl_cnt = QLabel(f"Выбрано: {len(self.file_paths)} из макс. {MAX_BATCH_RENAME_FILES}")
        lbl_cnt.setStyleSheet("font-size: 11.5px; color: #9ca3af; background: #25252b; border: 1px solid #35353c; border-radius: 10px; padding: 3px 10px;")
        hdr.addWidget(lbl_title)
        hdr.addStretch()
        hdr.addWidget(lbl_cnt)
        root.addLayout(hdr)

        # Карточка настроек
        card = QFrame()
        card.setStyleSheet("QFrame { background-color: #202026; border: 1px solid #32323a; border-radius: 8px; }")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(10)

        row_name = QHBoxLayout()
        row_name.setSpacing(10)
        lbl_base = QLabel("Новое имя:")
        lbl_base.setStyleSheet("font-size: 12px; font-weight: bold; color: #e5e7eb;")
        self.inp_base = QLineEdit()
        first_stem = os.path.splitext(os.path.basename(self.file_paths[0]))[0] if self.file_paths else ""
        self.inp_base.setText(first_stem)
        self.inp_base.setPlaceholderText("Введите базовое имя, например: Отпуск_Сочи")
        self.inp_base.selectAll()
        self.lbl_sample = QLabel("")
        self.lbl_sample.setStyleSheet("font-size: 11.5px; color: #60a5fa; background: rgba(59, 130, 246, 28); border: 1px solid rgba(96, 165, 250, 90); border-radius: 6px; padding: 4px 10px;")
        row_name.addWidget(lbl_base)
        row_name.addWidget(self.inp_base, 1)
        row_name.addWidget(self.lbl_sample)
        cl.addLayout(row_name)

        row_opts = QHBoxLayout()
        row_opts.setSpacing(12)

        lbl_sep = QLabel("Разделитель:")
        self.cb_sep = StyledComboBox()
        self.cb_sep.addItem("_ (подчёркивание)", "_")
        self.cb_sep.addItem("- (дефис)", "-")
        self.cb_sep.addItem("  (пробел)", " ")
        self.cb_sep.addItem("Без разделителя", "")
        self.cb_sep.setFixedWidth(155)

        lbl_start = QLabel("Начать с:")
        self.sp_start = QSpinBox()
        self.sp_start.setRange(1, 999)
        self.sp_start.setValue(1)
        self.sp_start.setFixedWidth(72)

        self.chk_zero_pad = QCheckBox("Ведущие нули (01 / 001)")
        self.chk_zero_pad.setChecked(True)

        self.chk_skip_busy = QCheckBox("Пропускать занятые номера")
        self.chk_skip_busy.setChecked(False)

        row_opts.addWidget(lbl_sep)
        row_opts.addWidget(self.cb_sep)
        row_opts.addWidget(lbl_start)
        row_opts.addWidget(self.sp_start)
        row_opts.addWidget(self.chk_zero_pad)
        row_opts.addWidget(self.chk_skip_busy)
        row_opts.addStretch()
        cl.addLayout(row_opts)
        root.addWidget(card)

        # Таблица предпросмотра
        lbl_prev = QLabel("Предпросмотр и проверка конфликтов:")
        lbl_prev.setStyleSheet("font-size: 12px; font-weight: bold; color: #9ca3af;")
        root.addWidget(lbl_prev)

        self.table = QTableWidget(len(self.file_paths), 3)
        self.table.setHorizontalHeaderLabels(["Было", "Станет", "Статус"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setStyleSheet(
            "QTableWidget { background-color: #1c1c21; alternate-background-color: #212127; color: #e5e7eb; "
            "border: 1px solid #32323a; border-radius: 8px; gridline-color: #2b2b33; font-size: 12px; } "
            "QHeaderView::section { background-color: #25252c; color: #9ca3af; border: none; "
            "border-bottom: 1px solid #32323a; padding: 6px 8px; font-weight: bold; font-size: 11.5px; } "
            "QTableWidget::item { padding: 4px 8px; } "
            "QScrollBar:vertical { width: 7px; background: transparent; } "
            "QScrollBar::handle:vertical { background: #3f3f46; border-radius: 3px; min-height: 20px; } "
            "QScrollBar::handle:vertical:hover { background: #3b82f6; } "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
        )
        root.addWidget(self.table, 1)

        # Нижняя панель статуса и кнопок
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet("font-size: 12px;")
        bottom.addWidget(self.lbl_status, 1)

        self.btn_cancel = QPushButton("Отмена")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.setStyleSheet(
            "QPushButton { background: #2a2a32; color: #d1d5db; border: 1px solid #3f3f46; border-radius: 6px; padding: 7px 18px; font-size: 12.5px; } "
            "QPushButton:hover { background: #34343e; color: #ffffff; }"
        )
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_ok = QPushButton("Переименовать")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.setStyleSheet(
            "QPushButton { background: #2563eb; color: #ffffff; border: 1px solid #3b82f6; border-radius: 6px; padding: 7px 20px; font-size: 12.5px; font-weight: bold; } "
            "QPushButton:hover { background: #3b82f6; } "
            "QPushButton:disabled { background: #25252b; color: #6b7280; border-color: #32323a; }"
        )
        self.btn_ok.clicked.connect(self.accept)

        bottom.addWidget(self.btn_cancel)
        bottom.addWidget(self.btn_ok)
        root.addLayout(bottom)

        # Сигналы обновления предпросмотра
        self.inp_base.textChanged.connect(self._recompute_preview)
        self.cb_sep.currentIndexChanged.connect(self._recompute_preview)
        self.sp_start.valueChanged.connect(self._recompute_preview)
        self.chk_zero_pad.toggled.connect(self._recompute_preview)
        self.chk_skip_busy.toggled.connect(self._recompute_preview)
        self.inp_base.returnPressed.connect(lambda: self.accept() if self.btn_ok.isEnabled() else None)

        self._recompute_preview()
        self.inp_base.setFocus()

    def _calc_pad_width(self, count: int, start_num: int) -> int:
        if not self.chk_zero_pad.isChecked():
            return 1
        max_num = start_num + max(0, count - 1)
        if count >= 100 or max_num >= 100:
            return max(3, len(str(max_num)))
        if count >= 10 or max_num >= 10:
            return 2
        return 1

    def _recompute_preview(self) -> None:
        base = self.inp_base.text().strip()
        sep = self.cb_sep.currentData()
        if sep is None:
            sep = "_"
        start_num = self.sp_start.value()
        skip_busy = self.chk_skip_busy.isChecked()
        pad_w = self._calc_pad_width(len(self.file_paths), start_num)

        first_ext = os.path.splitext(self.file_paths[0])[1] if self.file_paths else ".jpg"
        idx_sample = str(start_num).zfill(pad_w) if pad_w > 1 else str(start_num)
        sample_stem = base or "Имя"
        self.lbl_sample.setText(f"Пример: {sample_stem}{sep}{idx_sample}{first_ext}")

        selected_norm: Set[str] = {os.path.normcase(os.path.normpath(p)) for p in self.file_paths}
        used_targets: Set[str] = set()
        self.target_paths = {}
        conflicts_cnt = 0

        bad_chars = sorted(c for c in base if c in _FORBIDDEN_CHARS)
        invalid_base = (not base) or bool(bad_chars)

        cur_num = start_num
        for row, old_path in enumerate(self.file_paths):
            parent_dir = os.path.dirname(old_path)
            old_name = os.path.basename(old_path)
            ext = os.path.splitext(old_name)[1]

            if invalid_base:
                new_name = "—"
                status = "Введите имя" if not base else f"Запрещённые символы: {''.join(bad_chars)}"
                is_err = True
            else:
                if skip_busy:
                    while True:
                        idx_str = str(cur_num).zfill(pad_w) if pad_w > 1 else str(cur_num)
                        cand_name = f"{base}{sep}{idx_str}{ext}"
                        cand_path = os.path.join(parent_dir, cand_name)
                        cand_norm = os.path.normcase(os.path.normpath(cand_path))
                        disk_busy = (cand_norm not in selected_norm) and safe_path_exists(ensure_long_path(cand_path))
                        if cand_norm not in used_targets and not disk_busy:
                            new_name = cand_name
                            new_path = cand_path
                            new_norm = cand_norm
                            cur_num += 1
                            break
                        cur_num += 1
                else:
                    idx_str = str(cur_num).zfill(pad_w) if pad_w > 1 else str(cur_num)
                    new_name = f"{base}{sep}{idx_str}{ext}"
                    new_path = os.path.join(parent_dir, new_name)
                    new_norm = os.path.normcase(os.path.normpath(new_path))
                    cur_num += 1

                if new_norm in used_targets:
                    status = "Дубль в пакете"
                    is_err = True
                elif (new_norm not in selected_norm) and safe_path_exists(ensure_long_path(new_path)):
                    status = "Файл уже существует"
                    is_err = True
                else:
                    status = "✓ Готово"
                    is_err = False
                    used_targets.add(new_norm)
                    self.target_paths[old_path] = new_path

            if is_err:
                conflicts_cnt += 1

            it_old = QTableWidgetItem(old_name)
            it_new = QTableWidgetItem(new_name)
            it_st = QTableWidgetItem(status)
            it_st.setForeground(QColor("#f87171" if is_err else "#4ade80"))
            if is_err:
                it_new.setForeground(QColor("#fca5a5"))

            self.table.setItem(row, 0, it_old)
            self.table.setItem(row, 1, it_new)
            self.table.setItem(row, 2, it_st)

        self.has_errors = invalid_base or conflicts_cnt > 0
        self.btn_ok.setEnabled(not self.has_errors and len(self.file_paths) > 0)

        if invalid_base:
            msg = "Введите корректное базовое имя без символов \\ / : * ? \" < > |" if bad_chars else "Введите новое базовое имя"
            self.lbl_status.setText(msg)
            self.lbl_status.setStyleSheet("color: #f87171; font-size: 12px;")
        elif conflicts_cnt > 0:
            self.lbl_status.setText(f"Обнаружено конфликтов: {conflicts_cnt}. Измените имя или включите пропуск занятых номеров.")
            self.lbl_status.setStyleSheet("color: #f87171; font-size: 12px;")
        else:
            self.lbl_status.setText(f"Готово к переименованию: {len(self.file_paths)} файлов")
            self.lbl_status.setStyleSheet("color: #4ade80; font-size: 12px;")
