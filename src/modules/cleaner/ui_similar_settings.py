"""
ui_similar_settings.py: Панель настроек поиска похожих медиафайлов (SimilarSettingsPanel).
Выделено из ui_panels.py для соблюдения порога размера модулей.
"""

import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFrame,
    QScrollArea, QCheckBox, QComboBox, QLineEdit, QGridLayout, QSizePolicy,
    QListView, QMenu, QSlider, QDoubleSpinBox, QToolTip
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QEvent
from PyQt6.QtGui import QIcon, QPixmap, QImage, QPainter, QCursor
from config import AppContext
from modules.shared.ui_components import StyledCheckBox, StyledComboBox
from ui_widgets_base import DropZoneWidget, SizeFilterWidget
from utils_common import format_size
from .ui_widgets import SourceListItem, CleanSpinBox, ModeBadgeButton, CompactDropZone
from .settings_manager import SimilarSettings
from .ui_panels import load_svg_icon, load_svg_pixmap, ToolTipButton

class ToolTipLabel(QLabel):
    def enterEvent(self, event):
        QToolTip.showText(event.globalPosition().toPoint(), self.toolTip(), self)
        super().enterEvent(event)

class SimilarSettingsPanel(QWidget):
    add_folder_clicked = pyqtSignal()
    folder_dropped = pyqtSignal(str)
    files_dropped = pyqtSignal(list)
    clear_folders_clicked = pyqtSignal()
    open_filter_clicked = pyqtSignal()
    start_scan_clicked = pyqtSignal()
    clear_cache_clicked = pyqtSignal()
    settings_changed_for_rescan = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setStyleSheet("background-color: #1e1e1e;")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        
        self.settings_manager = SimilarSettings()
        
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(15, 4, 15, 4)
        self.layout.setSpacing(12)
        
        is_ru = (AppContext.LANG == "RU")
        
        # COL 1: Sources
        col_src = QVBoxLayout()
        col_src.setContentsMargins(0, 0, 0, 0)
        col_src.setSpacing(4)
        src_header = QHBoxLayout()
        src_header.setContentsMargins(0, 0, 0, 0)
        src_header.setSpacing(5)
        self.lbl_src_icon = QLabel()
        self.lbl_src_icon.setFixedSize(16, 16)
        self.lbl_src_icon.setStyleSheet("background: transparent; border: none;")
        self.lbl_src = QLabel()
        self.lbl_src.setStyleSheet("font-weight: bold; color: #888; font-size: 11px; font-family: 'Segoe UI'; padding: 2px 0px;")
        src_header.addWidget(self.lbl_src_icon)
        src_header.addWidget(self.lbl_src)
        src_header.addStretch()
        col_src.addLayout(src_header)
        
        self.sources_list_widget = QWidget()
        self.sources_list_widget.setStyleSheet("QWidget { background-color: #111111; }") 
        self.folder_list_layout = QVBoxLayout()
        self.folder_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        
        list_container_layout = QVBoxLayout(self.sources_list_widget)
        list_container_layout.setContentsMargins(0,0,0,0)
        list_container_layout.addLayout(self.folder_list_layout)
        list_container_layout.addStretch(1)
        
        self.drop_zone = DropZoneWidget()
        self.drop_zone.clicked.connect(self.add_folder_clicked.emit)
        self.drop_zone.folder_dropped.connect(self.folder_dropped.emit)
        self.drop_zone.files_dropped.connect(self.files_dropped.emit)
        self.drop_zone.clear_default_requested.connect(self.clear_folders_clicked.emit)
        self.drop_zone.btn_clear.show()
        self.drop_zone.lbl_text.setText(AppContext.tr("cln_dropzone_text"))
        self.drop_zone.setStyleSheet(self.drop_zone.styleSheet() + "margin: 10px;")
        
        # Warning Label
        self.lbl_warn = QLabel(AppContext.tr("cln_warn_system_folders"))
        self.lbl_warn.setWordWrap(True)
        self.lbl_warn.setStyleSheet("color: #777; font-size: 11px; margin: 0 15px 5px 15px; font-style: italic;")
        self.lbl_warn.setAlignment(Qt.AlignmentFlag.AlignCenter)
        list_container_layout.addWidget(self.lbl_warn)
        list_container_layout.addWidget(self.drop_zone)
        
        scroll_src = QScrollArea()
        scroll_src.setWidgetResizable(True)
        scroll_src.setWidget(self.sources_list_widget)
        scroll_src.setStyleSheet("QScrollArea { background-color: #111; border: 1px solid #333; border-radius: 6px; }")
        
        col_src.addWidget(scroll_src, 1)
        self.layout.addLayout(col_src, stretch=4)
        
        # COL 2: Filters
        col_filters = QVBoxLayout()
        col_filters.setContentsMargins(0, 0, 0, 0)
        col_filters.setSpacing(4)
        algo_header = QHBoxLayout()
        algo_header.setContentsMargins(0, 0, 0, 0)
        algo_header.setSpacing(5)
        self.lbl_algo_icon = QLabel()
        self.lbl_algo_icon.setFixedSize(16, 16)
        self.lbl_algo_icon.setStyleSheet("background: transparent; border: none;")
        self.lbl_algo = QLabel()
        self.lbl_algo.setStyleSheet("font-weight: bold; color: #888; font-size: 11px; font-family: 'Segoe UI'; padding: 2px 0px;")
        algo_header.addWidget(self.lbl_algo_icon)
        algo_header.addWidget(self.lbl_algo)
        algo_header.addStretch()
        
        self.btn_reset_settings = QPushButton(AppContext.tr("cln_btn_default"))
        self.btn_reset_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_settings.setStyleSheet("""
            QPushButton {
                background-color: #3b82f6;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 3px 8px;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #60a5fa; }
            QPushButton:disabled { background-color: #333; color: #666; }
        """)
        self.btn_reset_settings.clicked.connect(self._on_reset_settings_clicked)
        algo_header.addWidget(self.btn_reset_settings)
        
        col_filters.addLayout(algo_header)
        
        algo_frame = QFrame()
        algo_frame.setObjectName("algo_frame")
        algo_frame.setStyleSheet("QFrame#algo_frame { background-color: #252526; border: 1px solid #3e3e42; border-radius: 4px; }")
        algo_layout = QVBoxLayout(algo_frame)
        algo_layout.setContentsMargins(6, 6, 6, 6)
        algo_layout.setSpacing(6)
        
        # Cache line
        cache_layout = QHBoxLayout()
        cache_layout.setContentsMargins(0, 0, 0, 0)
        self.chk_cache = StyledCheckBox(AppContext.tr("cln_chk_cache"))
        self.chk_cache.setChecked(True)
        cache_layout.addWidget(self.chk_cache)
        cache_layout.addStretch()
        
        self.lbl_cache_size = QLabel("0 B")
        self.lbl_cache_size.setStyleSheet("color: #888; font-size: 12px; margin-right: 5px;")
        cache_layout.addWidget(self.lbl_cache_size)
        
        self.btn_clear_cache = QPushButton("")
        icons_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "icons")
        self.btn_clear_cache.setIcon(load_svg_icon(os.path.join(icons_dir, "trash-color.svg"), QSize(16, 16)))
        self.btn_clear_cache.setIconSize(QSize(16, 16))
        self.btn_clear_cache.setToolTip(AppContext.tr("cln_tip_clear_cache"))
        self.btn_clear_cache.setFixedSize(32, 32)
        self.btn_clear_cache.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_cache.setStyleSheet("""
            QPushButton { background-color: transparent; border: 1px solid #555; border-radius: 16px; padding: 0px; }
            QPushButton:hover { background-color: #444; border-color: #ef4444; }
        """)
        self.btn_clear_cache.clicked.connect(self.clear_cache_clicked.emit)
        cache_layout.addWidget(self.btn_clear_cache)
        algo_layout.addLayout(cache_layout)
        
        # Описания для тултипов алгоритмов и монотонности
        algo_info_tooltip = (
            "<b>Сравнение алгоритмов поиска:</b><br><br>"
            "• <b>pHash (Частотный)</b> — <i>Рекомендуемый по умолчанию</i>.<br>"
            "Анализирует частотные характеристики изображения. Обладает высочайшей точностью.<br>"
            "<b>Плюсы:</b> Идеален для скриншотов с текстом и водяных знаков. Практически исключает ложные коллизии.<br>"
            "<b>Минусы:</b> Работает чуть медленнее других на больших объемах данных.<br><br>"
            "• <b>dHash (Градиентный)</b> — <i>Быстрый структурный поиск</i>.<br>"
            "Сравнивает яркость соседних пикселей.<br>"
            "<b>Плюсы:</b> Отлично находит масштабированные и сжатые копии одной фотографии.<br>"
            "<b>Минусы:</b> Может давать ложные срабатывания на монотонных скриншотах на низких разрешениях.<br><br>"
            "• <b>aHash (Средний)</b> — <i>Простой хэш по средней яркости</i>.<br>"
            "<b>Плюсы:</b> Самый быстрый в расчете.<br>"
            "<b>Минусы:</b> Менее точный, чувствителен к изменению экспозиции и баланса белого."
        )
        monotone_info_tooltip = (
            "<b>Фильтр монотонных коллизий:</b><br>"
            "Анализирует дисперсию (контрастность) кадра.<br>"
            "Если картинка почти одноцветная (белый лист с текстом, чистое серое небо), "
            "программа автоматически повышает требования к сходству до 99-100%, "
            "чтобы предотвратить ложное объединение разных монотонных скриншотов в одну группу."
        )

        # Algorithm selection line
        algo_select_layout = QHBoxLayout()
        algo_select_layout.setContentsMargins(0, 0, 0, 0)
        algo_select_layout.setSpacing(6)
        
        self.lbl_algorithm = QLabel("Метод:" if is_ru else "Method:")
        self.lbl_algorithm.setStyleSheet("color: white; font-weight: bold; font-size: 13px;")
        algo_select_layout.addWidget(self.lbl_algorithm)
        
        self.combo_algorithm = StyledComboBox(height=24)
        self.combo_algorithm.addItems(["pHash (Частотный)", "dHash (Градиентный)", "aHash (Средний)"] if is_ru else ["pHash (Perceptual)", "dHash (Difference)", "aHash (Average)"])
        self.combo_algorithm.setCurrentIndex(0) # pHash по умолчанию
        self.combo_algorithm.setFixedWidth(155)
        algo_select_layout.addWidget(self.combo_algorithm)
        
        # Info icon for algorithm
        self.lbl_algo_info = ToolTipLabel("?")
        self.lbl_algo_info.setFixedSize(18, 18)
        self.lbl_algo_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_algo_info.setStyleSheet("""
            QLabel { background-color: #3b82f6; color: white; border-radius: 4px; font-weight: bold; font-size: 13px; font-family: 'Segoe UI', Arial; margin-left: 5px; }
            QLabel:hover { background-color: #2563eb; }
        """)
        self.lbl_algo_info.setToolTip(algo_info_tooltip)
        algo_select_layout.addWidget(self.lbl_algo_info)
        algo_select_layout.addStretch()
        
        # Monotone filter checkbox
        self.chk_monotone = StyledCheckBox("Фильтр монотонных" if is_ru else "Filter monotone")
        self.chk_monotone.setChecked(True)
        self.chk_monotone.setToolTip(monotone_info_tooltip)
        algo_select_layout.addWidget(self.chk_monotone)
        
        self.combo_video_frames = StyledComboBox(height=24)
        self.combo_video_frames.addItems(["1 кадр", "3 кадра", "5 кадров", "10 кадров"] if is_ru else ["1 frame", "3 frames", "5 frames", "10 frames"])
        self.combo_video_frames.setCurrentIndex(2)
        self.combo_video_frames.setFixedWidth(90)
        self.combo_video_frames.setVisible(False)
        self.combo_video_frames.currentIndexChanged.connect(self._on_setting_changed)
        algo_select_layout.addWidget(self.combo_video_frames)
        
        algo_layout.addLayout(algo_select_layout)
        
        # Media Type Selection Line
        media_layout = QHBoxLayout()
        media_layout.setContentsMargins(0, 0, 0, 0)
        media_layout.setSpacing(6)
        
        self.lbl_media_type = QLabel("Анализ:" if is_ru else "Analysis:")
        self.lbl_media_type.setStyleSheet("color: white; font-weight: bold; font-size: 13px;")
        media_layout.addWidget(self.lbl_media_type)
        
        self.combo_media_type = StyledComboBox(height=24)
        self.combo_media_type.addItems(["Изображения", "Аудио", "Видео"] if is_ru else ["Images", "Audio", "Video"])
        self.combo_media_type.currentIndexChanged.connect(self._on_media_type_changed)
        
        from logic_paths import get_fpcalc_exe, get_ffmpeg_exe
        
        has_audio = os.path.exists(get_fpcalc_exe())
        has_video = os.path.exists(get_ffmpeg_exe())
        model = self.combo_media_type.model()
        
        if not has_audio:
            item = model.item(1)
            if item:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip("Требуется fpcalc.exe в папке src/bin/" if is_ru else "fpcalc.exe is required in src/bin/")
                
        if not has_video:
            item = model.item(2)
            if item:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip("Требуется скачать ffmpeg и поместить в папку .mediakeeper/bin" if is_ru else "ffmpeg is required. Please download and place in .mediakeeper/bin")
                
        self.combo_media_type.setFixedWidth(135)
        media_layout.addWidget(self.combo_media_type)
        
        self.lbl_resolution = QLabel("Точность:" if is_ru else "Depth:")
        self.lbl_resolution.setStyleSheet("color: white; font-weight: bold; font-size: 13px; margin-left: 10px;")
        media_layout.addWidget(self.lbl_resolution)
        
        self.combo_resolution = StyledComboBox(height=24)
        self.combo_resolution.addItems(["3x3", "8x8", "16x16", "32x32", "64x64"])
        self.combo_resolution.setCurrentIndex(1) # 8x8 by default (теперь это индекс 1)
        self.combo_resolution.setFixedWidth(70)
        media_layout.addWidget(self.combo_resolution)
        
        # Info icon
        self.lbl_info_icon = ToolTipLabel("?")
        self.lbl_info_icon.setFixedSize(18, 18)
        self.lbl_info_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_info_icon.setStyleSheet("""
            QLabel { background-color: #3b82f6; color: white; border-radius: 4px; font-weight: bold; font-size: 13px; font-family: 'Segoe UI', Arial; margin-left: 5px; }
            QLabel:hover { background-color: #2563eb; }
        """)
        self.lbl_info_icon.setToolTip(
            "<b>Точность (Глубина):</b><br>"
            "3x3 — Сверхбыстро (только общие очертания).<br>"
            "8x8 — Очень быстро, грубый поиск (64 бит).<br>"
            "16x16 — Баланс, стандарт (256 бит).<br>"
            "32x32 — Высокая детализация (1024 бит).<br>"
            "64x64 — Экстремальная точность (4096 бит).<br><br>"
            "<i>Примечание: Данная настройка влияет на Изображения и Видео (анализ кадров). Для Аудио применяется универсальный акустический слепок.</i>"
        )
        media_layout.addWidget(self.lbl_info_icon)
        media_layout.addStretch()
        algo_layout.addLayout(media_layout)
        
        # Range and Details Line
        range_layout = QHBoxLayout()
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(6)
        
        self.lbl_range = QLabel("Диапазон:" if is_ru else "Range:")
        self.lbl_range.setStyleSheet("color: white; font-weight: bold; font-size: 13px;")
        range_layout.addWidget(self.lbl_range)
        
        self.combo_range = QComboBox()
        self.combo_range.addItems(["5%", "10%", "20%", "30%", "100%"])
        self.combo_range.setCurrentIndex(0) # 5%
        self.combo_range.setFixedHeight(24)
        self.combo_range.setFixedWidth(70)
        self.combo_range.setStyleSheet(self.combo_media_type.styleSheet())
        range_layout.addWidget(self.combo_range)
        range_layout.addStretch()
        algo_layout.addLayout(range_layout)
        
        # Wide Slider Line
        slider_layout = QHBoxLayout()
        slider_layout.setContentsMargins(0, 0, 0, 0)
        slider_layout.setSpacing(6)
        
        self.slider_similarity = QSlider(Qt.Orientation.Horizontal)
        self.slider_similarity.setRange(0, 500) # 0 to 500 mapped dynamically
        self.slider_similarity.setValue(416) # 95% mapped from 70-100 range
        self.slider_similarity.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider_similarity.setStyleSheet("""
            QSlider::groove:horizontal { border: 1px solid #444; height: 6px; background: #222; border-radius: 3px; }
            QSlider::sub-page:horizontal { background: #3b82f6; border-radius: 3px; }
            QSlider::handle:horizontal { background: #bbb; width: 14px; height: 14px; margin: -4px 0; border-radius: 7px; }
            QSlider::handle:horizontal:hover { background: white; }
        """)
        slider_layout.addWidget(self.slider_similarity)
        
        # Custom SpinBox block for Similarity
        UP_BASE64 = b'PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIyNCIgaGVpZ2h0PSIyNCIgdmlld0JveD0iMCAwIDI0IDI0IiBmaWxsPSJub25lIiBzdHJva2U9IiNmZmZmZmYiIHN0cm9rZS13aWR0aD0iMyIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJva2UtbGluZWpvaW49InJvdW5kIj48cGF0aCBkPSJtMTggMTUtNi02LTYgNiIvPjwvc3ZnPg=='
        DOWN_BASE64 = b'PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIyNCIgaGVpZ2h0PSIyNCIgdmlld0JveD0iMCAwIDI0IDI0IiBmaWxsPSJub25lIiBzdHJva2U9IiNmZmZmZmYiIHN0cm9rZS13aWR0aD0iMyIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJva2UtbGluZWpvaW49InJvdW5kIj48cGF0aCBkPSJtNiA5IDYgNiA2LTYiLz48L3N2Zz4='
        import base64
        from PyQt6.QtGui import QPixmap, QIcon
        def get_svg_icon(svg_b64):
            pix = QPixmap()
            pix.loadFromData(base64.b64decode(svg_b64))
            return QIcon(pix)
            
        spin_container = QFrame()
        spin_container.setFixedHeight(26)
        spin_container.setFixedWidth(84)
        spin_container.setStyleSheet("QFrame { background-color: #333; border: 1px solid #555; border-radius: 4px; }")
        sc_layout = QHBoxLayout(spin_container)
        sc_layout.setContentsMargins(0, 0, 0, 0)
        sc_layout.setSpacing(0)
        
        arrows_w = QWidget()
        arrows_w.setFixedWidth(20)
        arrows_w.setFixedHeight(24)
        al = QVBoxLayout(arrows_w)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(0)
        
        self.btn_up_sim = QPushButton()
        self.btn_up_sim.setFixedHeight(12)
        self.btn_up_sim.setIcon(get_svg_icon(UP_BASE64))
        self.btn_up_sim.setIconSize(QSize(8, 8))
        self.btn_up_sim.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_up_sim.setAutoRepeat(True)
        self.btn_up_sim.setStyleSheet("QPushButton { border: none; background: rgba(0, 0, 0, 0.2); border-top-left-radius: 4px; border-bottom: 1px solid #444; } QPushButton:hover { background: rgba(255, 255, 255, 0.1); }")
        
        self.btn_down_sim = QPushButton()
        self.btn_down_sim.setFixedHeight(12)
        self.btn_down_sim.setIcon(get_svg_icon(DOWN_BASE64))
        self.btn_down_sim.setIconSize(QSize(8, 8))
        self.btn_down_sim.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_down_sim.setAutoRepeat(True)
        self.btn_down_sim.setStyleSheet("QPushButton { border: none; background: rgba(0, 0, 0, 0.2); border-bottom-left-radius: 4px; } QPushButton:hover { background: rgba(255, 255, 255, 0.1); }")
        
        al.addWidget(self.btn_up_sim)
        al.addWidget(self.btn_down_sim)
        sc_layout.addWidget(arrows_w)
        
        from PyQt6.QtWidgets import QDoubleSpinBox
        self.spin_similarity = QDoubleSpinBox()
        self.spin_similarity.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.spin_similarity.setRange(70.00, 100.00)
        self.spin_similarity.setDecimals(2)
        self.spin_similarity.setSingleStep(0.01)
        self.spin_similarity.setValue(95.00)
        self.spin_similarity.setSuffix("%")
        self.spin_similarity.setFixedWidth(64)
        self.spin_similarity.setFixedHeight(24)
        self.spin_similarity.setStyleSheet("border: none; background: transparent; color: white; font-weight: bold; font-size: 13px; padding-left: 2px;")
        sc_layout.addWidget(self.spin_similarity)
        
        self.btn_up_sim.clicked.connect(self.spin_similarity.stepUp)
        self.btn_down_sim.clicked.connect(self.spin_similarity.stepDown)
        
        slider_layout.addWidget(spin_container)
        algo_layout.addLayout(slider_layout)
        
        # Connect Range logic
        self.combo_range.currentIndexChanged.connect(self._update_slider_range)
        self.combo_range.currentIndexChanged.connect(lambda: self.settings_changed_for_rescan.emit())
        self.slider_similarity.valueChanged.connect(self._on_slider_changed)
        self.spin_similarity.valueChanged.connect(self._on_spin_changed)
        self.spin_similarity.valueChanged.connect(lambda: self.settings_changed_for_rescan.emit())
        self.combo_resolution.currentIndexChanged.connect(lambda: self.settings_changed_for_rescan.emit())
        self.combo_algorithm.currentIndexChanged.connect(lambda: self.settings_changed_for_rescan.emit())
        self.chk_monotone.stateChanged.connect(lambda: self.settings_changed_for_rescan.emit())
        # Подключаем сигналы изменения настроек
        self.combo_algorithm.currentIndexChanged.connect(self._on_setting_changed)
        self.combo_resolution.currentIndexChanged.connect(self._on_setting_changed)
        self.chk_monotone.stateChanged.connect(self._on_setting_changed)
        self.spin_similarity.valueChanged.connect(self._on_setting_changed)
        self.combo_range.currentIndexChanged.connect(self._on_setting_changed)
        self.combo_media_type.currentIndexChanged.connect(self._on_media_type_changed)
        
        self._slider_updating = False
        
        # Применяем настройки по умолчанию для текущего режима
        self._apply_settings_from_manager()
        self._update_slider_range()
        
        # Size Filters
        size_widget = QWidget()
        size_layout = QHBoxLayout(size_widget)
        size_layout.setContentsMargins(0, 0, 0, 0)
        size_layout.setSpacing(6)
        
        self.lbl_size = QLabel(AppContext.tr("cln_size_filter"))
        self.lbl_size.setStyleSheet("color: #ccc; font-size: 12px; font-weight: bold;")
        size_layout.addWidget(self.lbl_size)
        
        self.size_widget = SizeFilterWidget()
        self.size_widget.valueChanged.connect(self.validate_size_inputs)
        size_layout.addWidget(self.size_widget)
        size_layout.addStretch()
        algo_layout.addWidget(size_widget)
        
        col_filters.addWidget(algo_frame)
        
        self.lbl_filter_status = QLabel(AppContext.tr("cln_filter_all"))
        self.lbl_filter_status.setStyleSheet("font-size: 12px; color: #ccc; margin-left: 2px; font-weight: bold; margin-top: 2px;")
        col_filters.addWidget(self.lbl_filter_status)
        col_filters.addStretch()
        
        self.btn_filter = QPushButton()
        self.btn_filter.setIcon(load_svg_icon(os.path.join(icons_dir, "loupe-color.svg"), QSize(16, 16)))
        self.btn_filter.setIconSize(QSize(16, 16))
        self.btn_filter.setFixedHeight(36)
        self.btn_filter.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filter.setEnabled(False)
        self.btn_filter.clicked.connect(self.open_filter_clicked.emit)
        self.btn_filter.setStyleSheet("QPushButton { background-color: #444; color: #fff; border: 1px solid #666; padding: 0 10px; border-radius: 4px; font-weight: bold; } QPushButton:hover { background-color: #555; color: white; border-color: #888; }")
        col_filters.addWidget(self.btn_filter)
        self.layout.addLayout(col_filters, stretch=3)
        
        # COL 3: Progress
        self.col_prog = QVBoxLayout()
        self.col_prog.setContentsMargins(0, 0, 0, 0)
        self.col_prog.setSpacing(4)
        prog_header = QHBoxLayout()
        prog_header.setContentsMargins(0, 0, 0, 0)
        prog_header.setSpacing(5)
        self.lbl_prog_icon = QLabel()
        self.lbl_prog_icon.setFixedSize(16, 16)
        self.lbl_prog_icon.setStyleSheet("background: transparent; border: none;")
        self.lbl_prog_header = QLabel()
        self.lbl_prog_header.setStyleSheet("font-weight: bold; color: #888; font-size: 11px; font-family: 'Segoe UI'; padding: 2px 0px;")
        prog_header.addWidget(self.lbl_prog_icon)
        prog_header.addWidget(self.lbl_prog_header)
        prog_header.addStretch()
        self.col_prog.addLayout(prog_header)
        
        metrics_frame = QFrame()
        metrics_frame.setObjectName("metrics_frame")
        metrics_frame.setStyleSheet("QFrame#metrics_frame { background: #252526; border: 1px solid #333; border-radius: 4px; }")
        gl = QGridLayout(metrics_frame)
        gl.setSpacing(6)
        gl.setContentsMargins(8, 8, 8, 8)
        
        lbl_style = "color: #cccccc; font-size: 15px;"
        val_style = "color: #ffffff; font-weight: bold; font-size: 15px;"
        
        self.lbl_scanned = QLabel(AppContext.tr("cln_lbl_scanned"))
        self.lbl_scanned.setStyleSheet(lbl_style)
        self.val_scanned = QLabel("0")
        self.val_scanned.setStyleSheet(val_style)
        self.val_scanned.setAlignment(Qt.AlignmentFlag.AlignRight)
        gl.addWidget(self.lbl_scanned, 0, 0)
        gl.addWidget(self.val_scanned, 0, 1)
        
        self.lbl_percent = QLabel("")
        self.lbl_percent.hide()
        self.lbl_dup = QLabel("Найдено групп похожих:" if is_ru else "Similar groups found:")
        self.lbl_dup.setStyleSheet(lbl_style)
        self.btn_duples = ModeBadgeButton("0")
        self.btn_duples.set_mode('disabled')
        cont_dup = QWidget()
        l_dup = QHBoxLayout(cont_dup)
        l_dup.setContentsMargins(0, 0, 0, 0)
        l_dup.addStretch()
        l_dup.addWidget(self.lbl_percent)
        l_dup.addWidget(self.btn_duples)
        gl.addWidget(self.lbl_dup, 1, 0)
        gl.addWidget(cont_dup, 1, 1)
        
        self.lbl_wasted = QLabel(AppContext.tr("cln_lbl_wasted"))
        self.lbl_wasted.setStyleSheet(lbl_style)
        self.val_wasted = QLabel("0 B")
        self.val_wasted.setStyleSheet(val_style)
        self.val_wasted.setAlignment(Qt.AlignmentFlag.AlignRight)
        gl.addWidget(self.lbl_wasted, 2, 0)
        gl.addWidget(self.val_wasted, 2, 1)
        
        self.lbl_zero = QLabel("")
        self.lbl_zero.hide()
        self.btn_zero = ModeBadgeButton("0")
        self.btn_zero.hide()
        
        self.lbl_empty = QLabel("")
        self.lbl_empty.hide()
        self.btn_empty = ModeBadgeButton("0")
        self.btn_empty.hide()
        
        self.val_curr_path = QLabel("...")
        self.val_curr_path.setStyleSheet("color: #888; font-style: italic; font-size: 12px;")
        self.val_curr_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.val_curr_path.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        gl.addWidget(self.val_curr_path, 5, 0, 1, 2)
        
        self.lbl_time = QLabel(AppContext.tr("cln_lbl_time"))
        self.lbl_time.setStyleSheet(lbl_style)
        self.val_time = QLabel("00:00.000")
        self.val_time.setStyleSheet(val_style)
        self.val_time.setAlignment(Qt.AlignmentFlag.AlignRight)
        gl.addWidget(self.lbl_time, 6, 0)
        gl.addWidget(self.val_time, 6, 1)
        
        self.col_prog.addWidget(metrics_frame)
        self.col_prog.addStretch()
        
        self.btn_scan = QPushButton(" " + AppContext.tr("cln_btn_start"))
        self.btn_scan.setFixedHeight(36)
        self.btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan.clicked.connect(self.start_scan_clicked.emit)
        self.btn_scan.setProperty("has_folders", False)
        
        self.col_prog.addWidget(self.btn_scan)
        self.layout.addLayout(self.col_prog, stretch=3)
        
        self.scan_stale = False
        self.update_ui_text()
        self.validate_size_inputs()

    def update_ui_text(self):
        icons_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "icons")
        
        self.lbl_src_icon.setPixmap(load_svg_pixmap(os.path.join(icons_dir, "folder-color.svg"), QSize(16, 16)))
        self.lbl_algo_icon.setPixmap(load_svg_pixmap(os.path.join(icons_dir, "gear-color.svg"), QSize(16, 16)))
        self.lbl_prog_icon.setPixmap(load_svg_pixmap(os.path.join(icons_dir, "loupe-color.svg"), QSize(16, 16), mirror_horizontal=True))

        raw_title = AppContext.tr("cln_src_title")
        clean_title = raw_title.replace("1.", "").strip() if raw_title.startswith("1.") else raw_title
        self.lbl_src.setText(f"1. {clean_title}")
        
        self.drop_zone.update_ui_text()
        self.lbl_warn.setText(AppContext.tr("cln_warn_system_folders"))
        
        raw_algo = AppContext.tr("cln_algo_title")
        clean = raw_algo.replace("2.", "").strip() if raw_algo.startswith("2.") else raw_algo
        self.lbl_algo.setText(f"2. {clean}")

        self.chk_cache.setText(AppContext.tr("cln_chk_cache"))
        self.btn_clear_cache.setToolTip(AppContext.tr("cln_tip_clear_cache"))
        self.btn_clear_cache.setIcon(load_svg_icon(os.path.join(icons_dir, "trash-color.svg"), QSize(16, 16)))
        self.btn_clear_cache.setIconSize(QSize(16, 16))
        
        self.btn_filter.setText(AppContext.tr("cln_btn_scan_types"))
        
        raw_prog = AppContext.tr("cln_prog_title")
        clean = raw_prog.replace("3.", "").strip() if raw_prog.startswith("3.") else raw_prog
        self.lbl_prog_header.setText(f"3. {clean}")

        self.lbl_scanned.setText(AppContext.tr("cln_lbl_scanned"))
        self.lbl_wasted.setText(AppContext.tr("cln_lbl_wasted"))
        self.lbl_time.setText(AppContext.tr("cln_lbl_time"))
        self.lbl_size.setText(AppContext.tr("cln_size_filter"))
        
        if hasattr(self, 'btn_abort') and self.btn_abort:
            self.btn_abort.setText(AppContext.tr("cln_btn_abort"))
            self.btn_abort.setToolTip(AppContext.tr("cln_tip_abort"))
        if hasattr(self, 'btn_stop_scan') and self.btn_stop_scan:
            self.btn_stop_scan.setText(AppContext.tr("cln_btn_reset"))
            self.btn_stop_scan.setToolTip(AppContext.tr("cln_tip_reset"))

    def validate_size_inputs(self):
        is_error = self.size_widget.has_error()
        has_folders = self.btn_scan.property("has_folders")
        should_enable = has_folders and not is_error
        self.btn_scan.setEnabled(should_enable)
        
        if should_enable:
            if getattr(self, 'scan_stale', False):
                self.btn_scan.setStyleSheet("""
                    QPushButton { background-color: #ea580c; color: white; font-weight: 900; font-size: 14px; border: 1px solid #f97316; border-radius: 6px; font-family: 'Segoe UI', 'Segoe UI Emoji'; padding: 4px; }
                    QPushButton:hover { background-color: #f97316; }
                """)
            else:
                self.btn_scan.setStyleSheet("""
                    QPushButton { background-color: #15803d; color: white; font-weight: 900; font-size: 14px; border: 1px solid #16a34a; border-radius: 6px; font-family: 'Segoe UI', 'Segoe UI Emoji'; padding: 4px; }
                    QPushButton:hover { background-color: #16a34a; }
                """)
        else:
            self.btn_scan.setStyleSheet("""
                QPushButton { background-color: #222; color: #555; font-weight: 900; font-size: 14px; border: 1px solid #333; border-radius: 6px; font-family: 'Segoe UI', 'Segoe UI Emoji'; padding: 4px; }
            """)

    def get_size_limits(self):
        return self.size_widget.get_min_bytes(), self.size_widget.get_max_bytes()

    def set_scan_enabled(self, enabled):
        self.btn_scan.setProperty("has_folders", enabled)
        self.validate_size_inputs()

    def set_current_path(self, path: str) -> None:
        if not path:
            self.val_curr_path.setText("...")
            self.val_curr_path.setToolTip("")
            return
            
        is_path = '/' in path or '\\' in path
        if not is_path:
            if self.val_curr_path.text() != "...": return
            else:
                self.val_curr_path.setText("...")
                self.val_curr_path.setToolTip("")
                return
        
        path_clean = path.replace('\\', '/')
        if len(path_clean) > 42:
            shrunk = path_clean[:12] + "..." + path_clean[-27:]
        else:
            shrunk = path_clean
            
        self.val_curr_path.setText(shrunk)
        self.val_curr_path.setToolTip(AppContext.tr("cln_tip_curr_scanning").format(path))

    def refresh_list_alignment(self):
        """Выравнивание ширины подписей папок в списке источников."""
        layout = self.folder_list_layout
        count = layout.count()
        if count == 0: return
        max_w = 0
        items = []
        for i in range(count):
            item = layout.itemAt(i)
            w = item.widget()
            if w and hasattr(w, 'get_ideal_name_width'):
                items.append(w)
                max_w = max(max_w, w.get_ideal_name_width())
        container_w = self.sources_list_widget.width()
        if container_w <= 0: container_w = 400
        limit = int(container_w * 0.5)
        target_w = min(max_w, limit)
        for w in items: w.set_name_label_width(target_w)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh_list_alignment()

    def update_media_types_availability(self):
        """Динамически включает или отключает форматы в выпадающем списке в зависимости от наличия исполняемых файлов."""
        from logic_paths import get_fpcalc_exe, get_ffmpeg_exe
        has_audio = os.path.exists(get_fpcalc_exe())
        has_video = os.path.exists(get_ffmpeg_exe())
        model = self.combo_media_type.model()
        is_ru = (AppContext.LANG == "RU")
        
        # Аудио (индекс 1)
        item_audio = model.item(1)
        if item_audio:
            if has_audio:
                item_audio.setFlags(item_audio.flags() | Qt.ItemFlag.ItemIsEnabled)
                item_audio.setToolTip("")
            else:
                item_audio.setFlags(item_audio.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item_audio.setToolTip("Требуется fpcalc.exe в папке src/bin/" if is_ru else "fpcalc.exe is required in src/bin/")
                
        # Видео (индекс 2)
        item_video = model.item(2)
        if item_video:
            if has_video:
                item_video.setFlags(item_video.flags() | Qt.ItemFlag.ItemIsEnabled)
                item_video.setToolTip("")
            else:
                item_video.setFlags(item_video.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item_video.setToolTip("Требуется скачать ffmpeg и поместить в папку .mediakeeper/bin" if is_ru else "ffmpeg is required. Please download and place in .mediakeeper/bin")

    def setup_scan_buttons(self, on_abort_click, on_stop_click) -> None:
        """Заменяет кнопку Сканировать на кнопки Стоп/Сброс на время сканирования и блокирует настройки."""
        self.btn_scan.hide()
        
        # Блокируем все настройки
        self.combo_media_type.setEnabled(False)
        self.combo_resolution.setEnabled(False)
        self.combo_algorithm.setEnabled(False)
        self.chk_monotone.setEnabled(False)
        self.combo_range.setEnabled(False)
        self.slider_similarity.setEnabled(False)
        self.spin_similarity.setEnabled(False)
        self.chk_cache.setEnabled(False)
        self.btn_clear_cache.setEnabled(False)
        self.btn_filter.setEnabled(False)
        self.size_widget.setEnabled(False)
        self.drop_zone.setEnabled(False)
        
        if not hasattr(self, 'scan_buttons_widget'):
            self.scan_buttons_widget = QWidget()
            layout = QHBoxLayout(self.scan_buttons_widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(10)
            self.btn_abort = QPushButton(AppContext.tr("cln_btn_abort"))
            self.btn_abort.setFixedHeight(36)
            self.btn_abort.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_abort.setToolTip(AppContext.tr("cln_tip_abort"))
            self.btn_abort.setStyleSheet("""
                QPushButton { background-color: #c2410c; color: white; font-weight: 900; font-size: 14px; border: 1px solid #9a3412; border-radius: 6px; padding: 4px; }
                QPushButton:hover { background-color: #ea580c; }
                QPushButton:disabled { background-color: #222; color: #555; border-color: #333; }
            """)
            self.btn_abort.clicked.connect(on_abort_click)
            self.btn_abort.hide() # Скрываем кнопку Прервать для поиска похожих
            
            self.btn_stop_scan = QPushButton(AppContext.tr("cln_btn_reset"))
            self.btn_stop_scan.setFixedHeight(36)
            self.btn_stop_scan.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_stop_scan.setToolTip(AppContext.tr("cln_tip_reset"))
            self.btn_stop_scan.setStyleSheet("""
                QPushButton { background-color: #991b1b; color: white; font-weight: 900; font-size: 14px; border: 1px solid #7f1d1d; border-radius: 6px; padding: 4px; }
                QPushButton:hover { background-color: #b91c1c; }
                QPushButton:disabled { background-color: #222; color: #555; border-color: #333; }
            """)
            self.btn_stop_scan.clicked.connect(on_stop_click)
            layout.addWidget(self.btn_stop_scan, 1)
            self.col_prog.addWidget(self.scan_buttons_widget)
        self.btn_stop_scan.setEnabled(True)
        self.btn_stop_scan.setText(AppContext.tr("cln_btn_reset"))
        self.scan_buttons_widget.show()

    def restore_scan_buttons(self) -> None:
        """Возвращает исходную кнопку Сканировать и разблокирует настройки."""
        if hasattr(self, 'scan_buttons_widget'):
            self.scan_buttons_widget.hide()
        self.btn_scan.show()
        
        # Разблокируем настройки
        self.combo_media_type.setEnabled(True)
        self.chk_cache.setEnabled(True)
        self.btn_clear_cache.setEnabled(True)
        self.btn_filter.setEnabled(True)
        self.size_widget.setEnabled(True)
        self.drop_zone.setEnabled(True)
        
        # Разблокируем остальные элементы с учетом выбранного типа медиа
        idx = self.combo_media_type.currentIndex()
        if idx == 1: # Аудио
            self.combo_resolution.setEnabled(False)
            self.combo_algorithm.setEnabled(False)
            self.chk_monotone.setEnabled(False)
            self.spin_similarity.setEnabled(False)
            self.slider_similarity.setEnabled(False)
            self.combo_range.setEnabled(False)
        else:
            self.combo_resolution.setEnabled(True)
            self.combo_algorithm.setEnabled(idx == 0 or idx == 2) # Изображения и видео
            self.chk_monotone.setEnabled(idx == 0)    # Только для изображений
            self.spin_similarity.setEnabled(True)
            self.slider_similarity.setEnabled(True)
            self.combo_range.setEnabled(True)
            
        # Обновим доступность медиа-форматов на случай, если за время работы сканера что-то изменилось
        self.update_media_types_availability()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls(): event.acceptProposedAction()
        else: event.ignore()

    def update_cache_info(self, size_str):
        self.lbl_cache_size.setText(size_str)
        self.btn_clear_cache.setEnabled(size_str != "0 B")

    def _update_slider_range(self):
        idx = self.combo_range.currentIndex()
        if idx == 0: span = 5.0
        elif idx == 1: span = 10.0
        elif idx == 2: span = 20.0
        elif idx == 3: span = 30.0
        else: span = 100.0
        
        min_val = 100.0 - span
        self.spin_similarity.setRange(min_val, 100.00)
        
        curr_val = self.spin_similarity.value()
        if curr_val < min_val:
            self.spin_similarity.setValue(min_val)
            
        self._sync_slider_from_spin()

    def _on_slider_changed(self, v):
        if self._slider_updating: return
        self._slider_updating = True
        
        min_val = self.spin_similarity.minimum()
        pct = min_val + (v / 500.0) * (100.0 - min_val)
        self.spin_similarity.setValue(pct)
        self._slider_updating = False

    def _on_spin_changed(self, v):
        if self._slider_updating: return
        self._slider_updating = True
        
        min_val = self.spin_similarity.minimum()
        span = 100.0 - min_val
        if span > 0:
            sv = int(((v - min_val) / span) * 500)
            self.slider_similarity.setValue(sv)
        else:
            self.slider_similarity.setValue(500)
        self._slider_updating = False
        
    def _sync_slider_from_spin(self):
        self._on_spin_changed(self.spin_similarity.value())

    def _on_media_type_changed(self, idx):
        self._apply_settings_from_manager()
        self.settings_changed_for_rescan.emit()
        
    def _apply_settings_from_manager(self):
        idx = self.combo_media_type.currentIndex()
        settings = self.settings_manager.load_settings(idx)
        
        # Блокируем сигналы, чтобы не зациклиться на сохранение
        self.combo_algorithm.blockSignals(True)
        self.combo_resolution.blockSignals(True)
        self.chk_monotone.blockSignals(True)
        self.spin_similarity.blockSignals(True)
        self.combo_range.blockSignals(True)
        self.combo_video_frames.blockSignals(True)
        
        # Видимость и доступность
        if idx == 1: # Аудио
            self.combo_resolution.setEnabled(False)
            self.spin_similarity.setEnabled(False)
            self.slider_similarity.setEnabled(False)
            self.combo_range.setEnabled(False)
            self.combo_algorithm.setEnabled(False)
            self.chk_monotone.setVisible(True)
            self.chk_monotone.setEnabled(False)
            self.combo_video_frames.setVisible(False)
        else:
            self.combo_resolution.setEnabled(True)
            self.spin_similarity.setEnabled(True)
            self.slider_similarity.setEnabled(True)
            self.combo_range.setEnabled(True)
            self.combo_algorithm.setEnabled(True)
            
            if idx == 0: # Изображения
                self.chk_monotone.setVisible(True)
                self.chk_monotone.setEnabled(True)
                self.combo_video_frames.setVisible(False)
            elif idx == 2: # Видео
                self.chk_monotone.setVisible(False)
                self.combo_video_frames.setVisible(True)
                self.combo_video_frames.setEnabled(True)
        
        # Устанавливаем значения
        self.combo_algorithm.setCurrentIndex(settings.get("algorithm", 0))
        self.combo_resolution.setCurrentIndex(settings.get("resolution", 1))
        self.chk_monotone.setChecked(settings.get("monotone_filter", False))
        self.combo_range.setCurrentIndex(settings.get("range", 0))
        self._update_slider_range()
        self.spin_similarity.setValue(settings.get("similarity", 95.0))
        self.combo_video_frames.setCurrentIndex(settings.get("video_frames", 2))
        
        # Разблокируем
        self.combo_algorithm.blockSignals(False)
        self.combo_resolution.blockSignals(False)
        self.chk_monotone.blockSignals(False)
        self.spin_similarity.blockSignals(False)
        self.combo_range.blockSignals(False)
        self.combo_video_frames.blockSignals(False)
        
    def _on_setting_changed(self, *args):
        idx = self.combo_media_type.currentIndex()
        data = {
            "algorithm": self.combo_algorithm.currentIndex(),
            "resolution": self.combo_resolution.currentIndex(),
            "monotone_filter": self.chk_monotone.isChecked(),
            "similarity": self.spin_similarity.value(),
            "range": self.combo_range.currentIndex(),
            "video_frames": self.combo_video_frames.currentIndex()
        }
        self.settings_manager.save_settings(idx, data)
        self.settings_changed_for_rescan.emit()
        
    def _on_reset_settings_clicked(self):
        idx = self.combo_media_type.currentIndex()
        self.settings_manager.reset_settings(idx)
        self._apply_settings_from_manager()
        self.settings_changed_for_rescan.emit()

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            paths = []
            for url in urls:
                path = url.toLocalFile()
                if os.path.isdir(path) or path.lower().endswith('.mkdump'):
                    paths.append(path)
            
            if len(paths) == 1:
                self.folder_dropped.emit(paths[0])
            elif len(paths) > 1:
                self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else: event.ignore()
