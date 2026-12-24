"""Режим одиночного просмотра (Лайтбокс) и галереи для модуля «База знаний»."""

import os
import shutil
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QImage, QImageReader, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from modules.cleaner.ui_preview import CleanerPreviewWidget
from modules.shared.kb_design_system import (
    DS_BG_SIDEBAR,
    DS_BG_WORKSPACE,
    DS_BORDER_BASE,
    DS_TEXT_MUTED,
    DS_TEXT_PRIMARY,
    PILL_ACTIVE_QSS,
    PILL_DEFAULT_QSS,
    SCROLLBAR_QSS,
)
from utils_extensions import AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS
from utils_io import ensure_long_path, safe_path_exists, strip_long_path_prefix


class KBLightboxWidget(QWidget):
    """Полноценный просмотрщик отобранной выборки: фото с зумом, видеоплеер, слайд-шоу и лента."""

    file_selected = pyqtSignal(str)  # fid
    export_finished = pyqtSignal(int, str)  # count, dest_dir

    def __init__(self, parent=None):
        super().__init__(parent)
        self.files: List[Dict[str, Any]] = []
        self.tags_map: Dict[str, Dict[str, Any]] = {}
        self.active_fid: Optional[str] = None
        self._zoom_1_1 = False
        self._overlay_on = True
        self._current_pixmap: Optional[QPixmap] = None

        self._slide_timer = QTimer(self)
        self._slide_timer.setInterval(2500)
        self._slide_timer.timeout.connect(lambda: self.step(1))

        self.setStyleSheet(f"KBLightboxWidget {{ background: #101013; color: {DS_TEXT_PRIMARY}; }} {SCROLLBAR_QSS}")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Сцена просмотра
        stage_wrap = QWidget()
        stage_wrap.setStyleSheet("background: #0d0d10;")
        sw_lay = QVBoxLayout(stage_wrap)
        sw_lay.setContentsMargins(0, 0, 0, 0)
        sw_lay.setSpacing(0)

        self.img_scroll = QScrollArea()
        self.img_scroll.setWidgetResizable(True)
        self.img_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_scroll.setStyleSheet("QScrollArea { background: #0d0d10; border: none; }")
        self.lbl_img = QLabel("Выберите файл")
        self.lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_img.setStyleSheet("background: #0d0d10; color: #71717a; font-size: 14px; border: none;")
        self.img_scroll.setWidget(self.lbl_img)
        sw_lay.addWidget(self.img_scroll, 1)

        self.media_player_w = CleanerPreviewWidget(self)
        self.media_player_w.hide()
        sw_lay.addWidget(self.media_player_w, 1)

        # Информационный оверлей под кадром (не перекрывает видеоконтролы и читаем)
        self.overlay_card = QFrame()
        self.overlay_card.setStyleSheet(
            f"QFrame {{ background: #18181d; border-top: 1px solid {DS_BORDER_BASE}; }}"
        )
        ol = QHBoxLayout(self.overlay_card)
        ol.setContentsMargins(12, 6, 12, 6)
        ol.setSpacing(12)
        self.lbl_ov_title = QLabel("—")
        self.lbl_ov_title.setStyleSheet("color: #ffffff; font-weight: bold; font-size: 12.5px; border: none;")
        self.lbl_ov_meta = QLabel("")
        self.lbl_ov_meta.setStyleSheet("color: #93c5fd; font-size: 11.5px; border: none;")
        self.lbl_ov_desc = QLabel("")
        self.lbl_ov_desc.setStyleSheet(f"color: {DS_TEXT_MUTED}; font-size: 11.5px; border: none;")
        self.lbl_ov_desc.setWordWrap(False)
        ol.addWidget(self.lbl_ov_title)
        ol.addWidget(self.lbl_ov_meta)
        ol.addWidget(self.lbl_ov_desc, 1)
        sw_lay.addWidget(self.overlay_card)

        root.addWidget(stage_wrap, 1)

        # Тулбар просмотрщика
        tb = QFrame()
        tb.setStyleSheet(f"QFrame {{ background: {DS_BG_SIDEBAR}; border-top: 1px solid {DS_BORDER_BASE}; }}")
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(10, 5, 10, 5)
        tbl.setSpacing(6)

        self.btn_prev = QPushButton("◀")
        self.btn_next = QPushButton("▶")
        self.btn_slide = QPushButton("▶ Слайд-шоу")
        self.btn_info = QPushButton("ℹ Инфо (I)")
        self.btn_zoom = QPushButton("🔍 1:1")
        self.btn_copy_img = QPushButton("📋 Копировать фото")
        self.btn_export = QPushButton("📁 Экспорт выборки")

        for b in (self.btn_prev, self.btn_next, self.btn_slide, self.btn_info, self.btn_zoom, self.btn_copy_img, self.btn_export):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(PILL_DEFAULT_QSS)
        self.btn_info.setStyleSheet(PILL_ACTIVE_QSS)

        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next.clicked.connect(lambda: self.step(1))
        self.btn_slide.clicked.connect(self.toggle_slideshow)
        self.btn_info.clicked.connect(self.toggle_overlay)
        self.btn_zoom.clicked.connect(self.toggle_zoom)
        self.btn_copy_img.clicked.connect(self.copy_current_image)
        self.btn_export.clicked.connect(self.export_filtered_files)

        tbl.addWidget(self.btn_prev)
        tbl.addWidget(self.btn_next)
        tbl.addWidget(self.btn_slide)
        tbl.addWidget(self.btn_info)
        tbl.addWidget(self.btn_zoom)
        tbl.addStretch()
        tbl.addWidget(self.btn_copy_img)
        tbl.addWidget(self.btn_export)
        root.addWidget(tb)

        # Лента миниатюр (Filmstrip)
        self.film_scroll = QScrollArea()
        self.film_scroll.setFixedHeight(74)
        self.film_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.film_scroll.setWidgetResizable(True)
        self.film_scroll.setStyleSheet(f"QScrollArea {{ background: #141418; border-top: 1px solid {DS_BORDER_BASE}; }}")
        self.film_wrap = QWidget()
        self.film_wrap.setStyleSheet("background: #141418;")
        self.film_lay = QHBoxLayout(self.film_wrap)
        self.film_lay.setContentsMargins(8, 6, 8, 6)
        self.film_lay.setSpacing(6)
        self.film_scroll.setWidget(self.film_wrap)
        root.addWidget(self.film_scroll)

    @staticmethod
    def _fid(f: Dict[str, Any]) -> str:
        return f.get("uuid") or f.get("full_path", "")

    def set_data(self, files: List[Dict[str, Any]], tags_map: Dict[str, Dict[str, Any]], active_fid: Optional[str]) -> None:
        self.files = list(files)
        self.tags_map = tags_map
        self.active_fid = active_fid
        if self.files and not any(self._fid(f) == self.active_fid for f in self.files):
            self.active_fid = self._fid(self.files[0])
        self._render_active()
        self._render_filmstrip()

    def _get_active_record(self) -> Optional[Dict[str, Any]]:
        for f in self.files:
            if self._fid(f) == self.active_fid:
                return f
        return self.files[0] if self.files else None

    def _render_active(self) -> None:
        rec = self._get_active_record()
        if not rec:
            self.stop_media()
            self.media_player_w.hide()
            self.img_scroll.show()
            self.lbl_img.setPixmap(QPixmap())
            self.lbl_img.setText("Нет файлов для отображения")
            self.lbl_ov_title.setText("—")
            self.lbl_ov_meta.setText("")
            self.lbl_ov_desc.setText("")
            return

        fp = rec.get("full_path", "")
        ext = os.path.splitext(fp or rec.get("file_name", ""))[1].lower()
        exists = bool(fp and safe_path_exists(fp))

        if exists and (ext in VIDEO_EXTS or ext in AUDIO_EXTS):
            self.img_scroll.hide()
            self.media_player_w.show()
            self.media_player_w.load_file(fp)
            self._current_pixmap = None
        else:
            self.media_player_w.stop_playback(True)
            self.media_player_w.hide()
            self.img_scroll.show()
            pm = None
            if exists and ext in IMAGE_EXTS:
                try:
                    reader = QImageReader(strip_long_path_prefix(fp))
                    reader.setAutoTransform(True)
                    img = reader.read()
                    if not img.isNull():
                        pm = QPixmap.fromImage(img)
                except Exception:
                    pm = None
            if pm is None and rec.get("thumbnail_blob"):
                tmp = QPixmap()
                if tmp.loadFromData(rec["thumbnail_blob"]):
                    pm = tmp
            self._current_pixmap = pm
            self._apply_image_scale()

        stars = "★" * int(rec.get("rating", 0) or 0)
        dt = "-".join(p for p in [rec.get("event_year", ""), rec.get("event_month", ""), rec.get("event_day", "")] if p)
        tag_names = [self.tags_map[tid]["name"] for tid in rec.get("tags", []) if tid in self.tags_map]
        self.lbl_ov_title.setText(rec.get("file_name", ""))
        parts = []
        if dt:
            parts.append(f"📅 {dt}")
        if stars:
            parts.append(stars)
        if tag_names:
            parts.append("🏷 " + ", ".join(tag_names[:5]))
        self.lbl_ov_meta.setText("  •  ".join(parts))
        self.lbl_ov_desc.setText((rec.get("description") or "").replace("\n", " "))

    def _apply_image_scale(self) -> None:
        if not self._current_pixmap or self._current_pixmap.isNull():
            self.lbl_img.setPixmap(QPixmap())
            self.lbl_img.setText("Предпросмотр недоступен")
            return
        if self._zoom_1_1:
            self.img_scroll.setWidgetResizable(False)
            self.lbl_img.setPixmap(self._current_pixmap)
            self.lbl_img.resize(self._current_pixmap.size())
        else:
            self.img_scroll.setWidgetResizable(True)
            vw = max(320, self.img_scroll.viewport().width() - 12)
            vh = max(240, self.img_scroll.viewport().height() - 12)
            self.lbl_img.setPixmap(
                self._current_pixmap.scaled(vw, vh, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.img_scroll.isVisible() and not self._zoom_1_1:
            self._apply_image_scale()

    def _render_filmstrip(self) -> None:
        while self.film_lay.count():
            it = self.film_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self.files:
            return
        idx = next((i for i, f in enumerate(self.files) if self._fid(f) == self.active_fid), 0)
        start = max(0, idx - 18)
        end = min(len(self.files), idx + 19)
        for f in self.files[start:end]:
            fid = self._fid(f)
            btn = QPushButton()
            btn.setFixedSize(76, 54)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            is_act = (fid == self.active_fid)
            btn.setStyleSheet(
                f"QPushButton {{ background: #1e1e24; border: 2px solid {'#3b82f6' if is_act else '#2e2e36'}; border-radius: 4px; padding: 0; }}"
            )
            if f.get("thumbnail_blob"):
                pm = QPixmap()
                if pm.loadFromData(f["thumbnail_blob"]):
                    from PyQt6.QtGui import QIcon
                    btn.setIcon(QIcon(pm.scaled(72, 50, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
                    btn.setIconSize(QSize(72, 50))
            else:
                btn.setText(f.get("ext", "").upper().lstrip(".") or "FILE")
            btn.clicked.connect(lambda _=False, x=fid: self.file_selected.emit(x))
            self.film_lay.addWidget(btn)
        self.film_lay.addStretch()

    def step(self, delta: int) -> None:
        if not self.files:
            return
        idx = next((i for i, f in enumerate(self.files) if self._fid(f) == self.active_fid), 0)
        nxt = self.files[(idx + delta) % len(self.files)]
        self.file_selected.emit(self._fid(nxt))

    def toggle_overlay(self) -> None:
        self._overlay_on = not self._overlay_on
        self.overlay_card.setVisible(self._overlay_on)
        self.btn_info.setStyleSheet(PILL_ACTIVE_QSS if self._overlay_on else PILL_DEFAULT_QSS)

    def toggle_zoom(self) -> None:
        self._zoom_1_1 = not self._zoom_1_1
        self.btn_zoom.setText("⬜ Вписать" if self._zoom_1_1 else "🔍 1:1")
        self.btn_zoom.setStyleSheet(PILL_ACTIVE_QSS if self._zoom_1_1 else PILL_DEFAULT_QSS)
        self._apply_image_scale()

    def toggle_slideshow(self) -> None:
        if self._slide_timer.isActive():
            self._slide_timer.stop()
            self.btn_slide.setText("▶ Слайд-шоу")
            self.btn_slide.setStyleSheet(PILL_DEFAULT_QSS)
        else:
            self._slide_timer.start()
            self.btn_slide.setText("⏸ Пауза")
            self.btn_slide.setStyleSheet(PILL_ACTIVE_QSS)

    def copy_current_image(self) -> None:
        if self._current_pixmap and not self._current_pixmap.isNull():
            QApplication.clipboard().setPixmap(self._current_pixmap)

    def export_filtered_files(self) -> None:
        if not self.files:
            return
        dest = QFileDialog.getExistingDirectory(self, "Выберите папку для экспорта выборки")
        if not dest:
            return
        copied = 0
        for f in self.files:
            src = f.get("full_path", "")
            if not src or not safe_path_exists(src):
                continue
            name = os.path.basename(src)
            dst = os.path.join(dest, name)
            stem, ext = os.path.splitext(name)
            n = 1
            while os.path.exists(ensure_long_path(dst)):
                dst = os.path.join(dest, f"{stem}_{n}{ext}")
                n += 1
            try:
                shutil.copy2(ensure_long_path(src), ensure_long_path(dst))
                copied += 1
            except Exception:
                pass
        self.export_finished.emit(copied, dest)

    def stop_media(self) -> None:
        self._slide_timer.stop()
        self.btn_slide.setText("▶ Слайд-шоу")
        self.btn_slide.setStyleSheet(PILL_DEFAULT_QSS)
        self.media_player_w.stop_playback(True)
