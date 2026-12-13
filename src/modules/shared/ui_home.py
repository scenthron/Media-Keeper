"""Встроенная вкладка «Главная» (перенесённый лаунчер) и хелперы режима запуска."""

import os
import configparser
import logging
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton
from PyQt6.QtGui import QPainter, QColor, QPixmap, QDesktopServices
from PyQt6.QtCore import Qt, QRect, QUrl, pyqtSignal

from config import AppContext, APP_VERSION
from logic_paths import get_app_data_dir
from modules.shared.ui_components import StyledComboBox
from modules.shared.ui_theme import BG_MAIN, TEXT_PRIMARY, TEXT_SECONDARY, TEXT_MUTED, COLOR_SUCCESS, COLOR_SUCCESS_HOVER
from modules.shared.update_checker import UpdateCheckWorker, RELEASES_PAGE_URL

HOME_TAB_INDEX = 4
_VALID_STARTUP_MODES = ("home", "0", "1", "2", "3", "last")


def _settings_path() -> str:
    return os.path.join(get_app_data_dir(), "settings.ini")


def _read_general_value(key: str, default: str) -> str:
    path = _settings_path()
    cp = configparser.ConfigParser()
    if os.path.exists(path):
        try:
            cp.read(path, encoding="utf-8")
        except Exception as e:
            logging.debug(f"[Home] Failed to read settings.ini: {e}")
    return cp.get("General", key, fallback=default)


def _write_general_value(key: str, value: str) -> None:
    path = _settings_path()
    cp = configparser.ConfigParser()
    if os.path.exists(path):
        try:
            cp.read(path, encoding="utf-8")
        except Exception as e:
            logging.debug(f"[Home] Failed to read settings.ini before write: {e}")
    if not cp.has_section("General"):
        cp.add_section("General")
    cp.set("General", key, str(value))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            cp.write(f)
    except Exception as e:
        logging.error(f"[Home] Failed to save settings.ini: {e}")


def get_startup_mode() -> str:
    mode = _read_general_value("startup_mode", "home").strip().lower()
    return mode if mode in _VALID_STARTUP_MODES else "home"


def save_startup_mode(mode: str) -> None:
    if mode in _VALID_STARTUP_MODES:
        _write_general_value("startup_mode", mode)


def get_last_tab() -> int:
    raw = _read_general_value("last_tab", str(HOME_TAB_INDEX))
    try:
        idx = int(raw)
        return idx if idx in (0, 1, 2, 3, HOME_TAB_INDEX) else HOME_TAB_INDEX
    except ValueError:
        return HOME_TAB_INDEX


def save_last_tab(index: int) -> None:
    if index in (0, 1, 2, 3, HOME_TAB_INDEX):
        _write_general_value("last_tab", str(index))


def resolve_initial_tab() -> int:
    mode = get_startup_mode()
    if mode == "home":
        return HOME_TAB_INDEX
    if mode == "last":
        return get_last_tab()
    try:
        idx = int(mode)
        return idx if idx in (0, 1, 2, 3) else HOME_TAB_INDEX
    except ValueError:
        return HOME_TAB_INDEX


class _LauncherCanvas(QWidget):
    zone_clicked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.base_path = AppContext._get_base_path()
        self.image_en_path = os.path.join(self.base_path, "launcher", "launcher-en.png")
        self.image_ru_path = os.path.join(self.base_path, "launcher", "launcher-ru.png")
        self.overlay_files = {
            "editor": "Cel_conv.png",
            "cleaner": "Cel_dub.png",
            "analyzer": "Cel_mapdisk.png",
            "sorter": "Cel_sorter.png",
            "exit": "Open_gates.png",
            "lang": "Select_lang.png",
        }
        self.scale_factor = 1.5
        self.bg_pixmap = None
        self.overlays = {}
        self.hovered_zone = None
        self.setMouseTracking(True)
        self.zones = {
            "lang":     {"rect": QRect(int(66 / self.scale_factor), int(26 / self.scale_factor), int(74 / self.scale_factor), int(49 / self.scale_factor))},
            "exit":     {"rect": QRect(int(1240 / self.scale_factor), int(15 / self.scale_factor), int(85 / self.scale_factor), int(101 / self.scale_factor))},
            "sorter":   {"rect": QRect(int(72 / self.scale_factor), int(190 / self.scale_factor), int(581 / self.scale_factor), int(243 / self.scale_factor))},
            "editor":   {"rect": QRect(int(72 / self.scale_factor), int(505 / self.scale_factor), int(581 / self.scale_factor), int(229 / self.scale_factor))},
            "analyzer": {"rect": QRect(int(727 / self.scale_factor), int(190 / self.scale_factor), int(581 / self.scale_factor), int(243 / self.scale_factor))},
            "cleaner":  {"rect": QRect(int(727 / self.scale_factor), int(505 / self.scale_factor), int(581 / self.scale_factor), int(229 / self.scale_factor))},
        }
        self.load_background()

    def load_background(self):
        path = self.image_ru_path if AppContext.LANG == "RU" else self.image_en_path
        self.bg_pixmap = QPixmap(path) if os.path.exists(path) else None
        if self.bg_pixmap and not self.bg_pixmap.isNull():
            w = int(self.bg_pixmap.width() / self.scale_factor)
            h = int(self.bg_pixmap.height() / self.scale_factor)
            self.bg_pixmap = self.bg_pixmap.scaled(
                w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self.setFixedSize(self.bg_pixmap.size())
        else:
            self.setFixedSize(int(1400 / self.scale_factor), int(800 / self.scale_factor))
        self._load_overlays()
        self.update()

    def _load_overlays(self):
        self.overlays = {}
        for key, filename in self.overlay_files.items():
            path = os.path.join(self.base_path, "launcher", filename)
            pixmap = QPixmap(path) if os.path.exists(path) else None
            if pixmap and not pixmap.isNull():
                if self.bg_pixmap and not self.bg_pixmap.isNull():
                    pixmap = pixmap.scaled(
                        self.bg_pixmap.size(),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                else:
                    w = int(pixmap.width() / self.scale_factor)
                    h = int(pixmap.height() / self.scale_factor)
                    pixmap = pixmap.scaled(
                        w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                    )
                self.overlays[key] = pixmap
            else:
                self.overlays[key] = None

    def mouseMoveEvent(self, event):
        pos = event.pos()
        found = None
        for key, data in self.zones.items():
            if data["rect"].contains(pos):
                found = key
                break
        if found != self.hovered_zone:
            self.hovered_zone = found
            self.setCursor(Qt.CursorShape.PointingHandCursor if found else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        if self.hovered_zone is not None:
            self.hovered_zone = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.hovered_zone:
            self.zone_clicked.emit(self.hovered_zone)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.bg_pixmap and not self.bg_pixmap.isNull():
            painter.drawPixmap(0, 0, self.bg_pixmap)
        else:
            painter.fillRect(self.rect(), QColor(30, 30, 30))
        if self.hovered_zone and self.hovered_zone in self.overlays:
            ovl = self.overlays[self.hovered_zone]
            if ovl and not ovl.isNull():
                painter.drawPixmap(0, 0, ovl)


class HomeView(QWidget):
    module_requested = pyqtSignal(int)
    language_toggled = pyqtSignal()
    exit_requested = pyqtSignal()

    _ZONE_TO_TAB = {
        "sorter": 0,
        "editor": 1,
        "cleaner": 2,
        "analyzer": 3,
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("HomeView { background-color: #0F0D18; }")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Standard top toolbar matching other modules (space left for hamburger button)
        toolbar = QFrame()
        toolbar.setFixedHeight(40)
        toolbar.setStyleSheet("QFrame { background-color: #333333; border-bottom: 1px solid #444444; }")
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(62, 0, 16, 0)
        tb_layout.setSpacing(10)

        self.lbl_title = QLabel(AppContext.tr("tab_home"))
        self.lbl_title.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 15px; font-weight: bold; border: none; background: transparent;"
        )
        tb_layout.addWidget(self.lbl_title)
        tb_layout.addStretch()

        self._update_worker = None
        self._update_url = ""
        self._update_state = "idle"  # idle | checking | update | up_to_date | error
        self._latest_version = ""

        self.lbl_version = QLabel(f"v{APP_VERSION.lstrip('vV')}")
        self.lbl_version.setStyleSheet(
            f"color: {TEXT_MUTED}; font-size: 12px; border: none; background: transparent;"
        )
        tb_layout.addWidget(self.lbl_version)

        self.btn_update = QPushButton()
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.setFixedHeight(26)
        self.btn_update.clicked.connect(self._on_update_button_clicked)
        tb_layout.addWidget(self.btn_update)
        self._refresh_update_button()

        root.addWidget(toolbar)

        # Centered fixed-size launcher canvas + startup mode selector underneath
        body = QVBoxLayout()
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(16)
        body.addStretch()

        canvas_row = QHBoxLayout()
        canvas_row.addStretch()
        self.canvas = _LauncherCanvas()
        self.canvas.zone_clicked.connect(self._on_zone_clicked)
        canvas_row.addWidget(self.canvas)
        canvas_row.addStretch()
        body.addLayout(canvas_row)

        startup_row = QHBoxLayout()
        startup_row.setSpacing(10)
        startup_row.addStretch()

        self.lbl_startup = QLabel(AppContext.tr("startup_mode_label"))
        self.lbl_startup.setStyleSheet(
            f"color: {TEXT_SECONDARY}; font-size: 13px; background: transparent; border: none;"
        )
        startup_row.addWidget(self.lbl_startup)

        self.cb_startup = StyledComboBox()
        self.cb_startup.setMinimumWidth(240)
        self.cb_startup.currentIndexChanged.connect(self._on_startup_mode_changed)
        startup_row.addWidget(self.cb_startup)

        startup_row.addStretch()
        body.addLayout(startup_row)
        body.addStretch()

        root.addLayout(body, stretch=1)
        self._populate_startup_combo()

    def _populate_startup_combo(self):
        current = get_startup_mode()
        self.cb_startup.blockSignals(True)
        self.cb_startup.clear()
        options = [
            ("home", AppContext.tr("startup_mode_home")),
            ("0", AppContext.tr("tab_sorter")),
            ("3", AppContext.tr("tab_analyzer")),
            ("2", AppContext.tr("tab_cleaner")),
            ("1", AppContext.tr("tab_converter")),
            ("last", AppContext.tr("startup_mode_last")),
        ]
        selected_idx = 0
        for i, (mode, label) in enumerate(options):
            self.cb_startup.addItem(label, mode)
            if mode == current:
                selected_idx = i
        self.cb_startup.setCurrentIndex(selected_idx)
        self.cb_startup.blockSignals(False)

    def _on_startup_mode_changed(self, idx: int):
        mode = self.cb_startup.itemData(idx)
        if mode:
            save_startup_mode(str(mode))

    def _on_zone_clicked(self, zone: str):
        if zone == "exit":
            self.exit_requested.emit()
        elif zone == "lang":
            self.language_toggled.emit()
        elif zone in self._ZONE_TO_TAB:
            self.module_requested.emit(self._ZONE_TO_TAB[zone])

    def _refresh_update_button(self):
        is_ru = AppContext.is_ru()
        base_style = (
            "QPushButton { background-color: #444444; color: #eeeeee; border: 1px solid #555555; "
            "border-radius: 4px; padding: 0px 10px; font-size: 12px; font-weight: bold; }"
            "QPushButton:hover { background-color: #555555; border-color: #777777; }"
            "QPushButton:disabled { color: #888888; }"
        )
        if self._update_state == "checking":
            self.btn_update.setText("Проверка..." if is_ru else "Checking...")
            self.btn_update.setEnabled(False)
            self.btn_update.setStyleSheet(base_style)
        elif self._update_state == "update":
            ver = self._latest_version
            self.btn_update.setText(f"Скачать {ver}" if is_ru else f"Download {ver}")
            self.btn_update.setEnabled(True)
            self.btn_update.setStyleSheet(
                f"QPushButton {{ background-color: {COLOR_SUCCESS}; color: #ffffff; border: none; "
                f"border-radius: 4px; padding: 0px 10px; font-size: 12px; font-weight: bold; }}"
                f"QPushButton:hover {{ background-color: {COLOR_SUCCESS_HOVER}; }}"
            )
        elif self._update_state == "up_to_date":
            self.btn_update.setText("Актуальная версия" if is_ru else "Up to date")
            self.btn_update.setEnabled(True)
            self.btn_update.setStyleSheet(base_style)
        elif self._update_state == "error":
            self.btn_update.setText("Ошибка проверки" if is_ru else "Check failed")
            self.btn_update.setEnabled(True)
            self.btn_update.setStyleSheet(base_style)
        else:
            self.btn_update.setText("Проверить обновления" if is_ru else "Check for updates")
            self.btn_update.setEnabled(True)
            self.btn_update.setStyleSheet(base_style)

    def _on_update_button_clicked(self):
        if self._update_state == "update" and self._update_url:
            QDesktopServices.openUrl(QUrl(self._update_url or RELEASES_PAGE_URL))
            return
        if self._update_worker and self._update_worker.isRunning():
            return
        self._update_state = "checking"
        self.btn_update.setToolTip("")
        self._refresh_update_button()
        self._update_worker = UpdateCheckWorker(APP_VERSION, parent=self)
        self._update_worker.check_finished.connect(self._on_update_check_finished)
        self._update_worker.start()

    def _on_update_check_finished(self, result: dict):
        status = result.get("status", "error")
        self._latest_version = result.get("latest_version", "")
        self._update_url = result.get("url", RELEASES_PAGE_URL)
        self._update_state = status if status in ("update", "up_to_date", "error") else "error"
        if self._update_state == "error":
            self.btn_update.setToolTip(result.get("error", ""))
        else:
            self.btn_update.setToolTip("")
        self._refresh_update_button()

    def update_ui_text(self):
        self.lbl_title.setText(AppContext.tr("tab_home"))
        self.lbl_startup.setText(AppContext.tr("startup_mode_label"))
        self.canvas.load_background()
        self._populate_startup_combo()
        self._refresh_update_button()
