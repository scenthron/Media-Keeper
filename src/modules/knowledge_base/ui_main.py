"""Главный экран модуля «База знаний» (Этап 1 MVP по макету v1.16)."""

import configparser
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QDate, QObject, QPoint, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QCursor, QDesktopServices, QIcon, QImage, QImageReader, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config import AppContext
from logic_paths import get_app_data_dir
from modules.knowledge_base.db_schema import KnowledgeBaseDB, SchemaVersionError
from modules.knowledge_base.ui_lightbox import KBLightboxWidget
from modules.knowledge_base.ui_dialogs import (
    ActionLogDialog,
    DarkConfirmDialog,
    DarkPromptDialog,
    DatabaseEditorDialog,
    EntityBuilderDialog,
    ExtFilterDialog,
    QuickPreviewSettingsDialog,
    RelinkMissingDialog,
)
from modules.knowledge_base.ui_widgets import (
    FlowLayout,
    KBFileCardWidget,
    QuickPreviewPopup,
    TagChipWidget,
    TagsOverflowPopover,
    DescTextEdit,
    copy_file_to_clipboard,
    extract_hashtags,
    format_size_short,
    middle_elide,
)
from modules.knowledge_base.worker_scan import (
    KBIntakeWorker,
    KBRelinkScanWorker,
    KBVideoFrameWorker,
    is_cloud_offline_file,
)
from modules.shared.kb_design_system import (
    COMBO_COMPACT_QSS,
    COMPACT_INPUT_QSS,
    PILL_ACTIVE_QSS,
    PILL_ASSIGN_QSS,
    PILL_DANGER_SOLID_QSS,
    PILL_DEFAULT_QSS,
    SCROLLBAR_QSS,
    SEARCH_INPUT_QSS,
    DesignDateEdit,
    DesignGroupHeader,
    DesignStarRating,
    DesignStatusRow,
    DesignSubgroupBox,
    make_design_pill,
)
from modules.shared.ui_components import StyledComboBox
from modules.shared.ui_theme import BG_MAIN, BG_PANEL, BORDER_DEFAULT, TEXT_MUTED, TEXT_PRIMARY
from utils_common import reveal_in_explorer
from utils_extensions import IMAGE_EXTS, VIDEO_EXTS
from utils_io import ensure_long_path, safe_path_exists, strip_long_path_prefix

MONTH_NAMES = {
    "01": "01 Январь", "02": "02 Февраль", "03": "03 Март", "04": "04 Апрель",
    "05": "05 Май", "06": "06 Июнь", "07": "07 Июль", "08": "08 Август",
    "09": "09 Сентябрь", "10": "10 Октябрь", "11": "11 Ноябрь", "12": "12 Декабрь",
}


class _PreviewSplitterHandle(QFrame):
    """Тонкий вертикальный разделитель под областью превью для изменения высоты мышью."""

    resized = pyqtSignal(int)
    resize_finished = pyqtSignal(int)

    def __init__(self, get_height_cb, parent=None):
        super().__init__(parent)
        self._get_height = get_height_cb
        self._dragging = False
        self._start_y = 0
        self._start_h = 160
        self._last_h = 160
        self.setFixedHeight(8)
        self.setCursor(Qt.CursorShape.SplitVCursor)
        self.setToolTip("Потяните вверх или вниз, чтобы изменить высоту превью")
        self.setStyleSheet(
            "QFrame { background: transparent; border: none; } "
            "QFrame:hover { background: rgba(59, 130, 246, 45); border-radius: 3px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 3, 24, 3)
        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet("background: #3f3f46; border-radius: 1px; border: none;")
        lay.addWidget(line)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_y = int(event.globalPosition().y())
            self._start_h = self._get_height()
            self._last_h = self._start_h
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            dy = int(event.globalPosition().y()) - self._start_y
            new_h = max(100, min(420, self._start_h + dy))
            if new_h != self._last_h:
                self._last_h = new_h
                self.resized.emit(new_h)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.resize_finished.emit(self._last_h)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _DropCardFrame(QFrame):
    """Карточка левой панели с собственной drop-зоной (для .mkdb или папок поиска)."""

    _NORMAL_QSS = f"QFrame#dropCard {{ background: {BG_PANEL}; border: 1px solid #35353a; border-radius: 8px; }}"
    _HOVER_QSS = "QFrame#dropCard { background: rgba(34, 197, 94, 24); border: 2px dashed #22c55e; border-radius: 8px; }"

    def __init__(self, accept_mode: str, on_drop, parent=None):
        super().__init__(parent)
        self.setObjectName("dropCard")
        self.accept_mode = accept_mode
        self.on_drop = on_drop
        self.setAcceptDrops(True)
        self.setStyleSheet(self._NORMAL_QSS)

    def _filter_urls(self, event) -> List[str]:
        if not event.mimeData().hasUrls():
            return []
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if self.accept_mode == "mkdb":
            return [p for p in paths if p.lower().endswith(".mkdb")]
        if self.accept_mode == "dirs":
            return [p for p in paths if os.path.isdir(ensure_long_path(p))]
        return paths

    def dragEnterEvent(self, event) -> None:
        if self._filter_urls(event):
            self.setStyleSheet(self._HOVER_QSS)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self.setStyleSheet(self._NORMAL_QSS)

    def dropEvent(self, event) -> None:
        self.setStyleSheet(self._NORMAL_QSS)
        matched = self._filter_urls(event)
        if matched:
            event.acceptProposedAction()
            self.on_drop(matched)
        else:
            event.ignore()


class KnowledgeBaseModule(QWidget):
    """Модуль «База знаний» (тег-каталог с одной активной `.mkdb` за раз)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

        self.db: Optional[KnowledgeBaseDB] = None
        self.known_dbs: List[str] = []
        self.files_cache: List[Dict[str, Any]] = []
        self.groups_cache: List[Dict[str, Any]] = []
        self.subgroups_cache: List[Dict[str, Any]] = []
        self.tags_cache: List[Dict[str, Any]] = []
        self.tags_map: Dict[str, Dict[str, Any]] = {}

        # Состояние фильтров и UI
        self.filter_mode = "types"  # types | exts
        self.active_types: Set[str] = {"image", "video", "audio", "other"}
        self.active_exts: Set[str] = set()
        self.visible_statuses: Set[str] = {"new", "found", "not_found"}
        self.attr_filters: Dict[str, str] = {"tags": "all", "date": "all", "desc": "all"}
        self.rating_op = ">="
        self.rating_star = 0
        self.no_rating_only = False
        self.date_field = "event"  # event | added | file
        self.year_filter = "all"
        self.month_filter = "all"
        self.day_filter = "all"
        self.date_from = ""
        self.date_to = ""
        self.search_text = ""
        self.tag_logic = "AND"  # AND | OR
        self.selected_tags: Set[str] = set()
        self.negated_tags: Set[str] = set()
        self.selected_hashtags: Set[str] = set()
        self.negated_hashtags: Set[str] = set()

        self.sort_dir = "asc"
        self.sort_by = "name"
        self.view_mode = "grid"  # grid | table | lightbox
        self.focus_mode = False
        self.cur_page = 1
        self.page_size = 100
        self.adv_date_open = False
        self.preview_height = 160
        self._active_preview_pm: Optional[QPixmap] = None
        self._active_preview_fid: Optional[str] = None
        self._active_preview_ext: str = ""
        self._pending_video_req: Optional[Tuple[str, str]] = None
        self._video_frame_worker: Optional[KBVideoFrameWorker] = None
        self._video_frame_timer = QTimer(self)
        self._video_frame_timer.setSingleShot(True)
        self._video_frame_timer.timeout.connect(self._start_video_frame_worker)
        self.tag_mode = "filter"  # filter | assign
        self.assign_submode = "normal"  # normal | edit | delete
        self.quick_preview_on = True
        self._large_popup = None
        self._pending_hover_fid: Optional[str] = None
        self._pending_hover_pos: Optional[QPoint] = None
        self._hover_open_timer = QTimer(self)
        self._hover_open_timer.setSingleShot(True)
        self._hover_open_timer.timeout.connect(self._open_pending_hover_popup)
        self._hover_close_timer = QTimer(self)
        self._hover_close_timer.setSingleShot(True)
        self._hover_close_timer.timeout.connect(self._check_close_hover_popup)

        self.active_file_uuid: Optional[str] = None
        self.multi_select: Set[str] = set()
        self.intake_items: Optional[List[Dict[str, Any]]] = None
        self._workers: List[Any] = []
        self.card_tag_priority: Dict[str, int] = {}

        self.tags_popover = TagsOverflowPopover(self)
        self.tags_popover.tag_clicked.connect(self._on_popover_tag_clicked)
        self.tags_popover.hashtag_clicked.connect(self._toggle_search_hashtag)
        self.quick_popup = QuickPreviewPopup(self)

        self._build_ui()
        self._bind_shortcuts()
        self._load_known_dbs()

    # ── Config persistence ───────────────────────────────────────────────────
    def _cfg_path(self) -> str:
        return os.path.join(get_app_data_dir(), "kb_settings.ini")

    def _default_db_path(self) -> str:
        return os.path.join(get_app_data_dir(), "knowledge_bases", "Main_Archive.mkdb")

    def _load_known_dbs(self) -> None:
        # По договорённости при старте открываем с пустым списком (пользователь выбирает/создаёт базу вручную)
        self.known_dbs = []
        self.db = None
        self._refresh_all_ui()

    def _save_known_dbs(self) -> None:
        cp = configparser.ConfigParser()
        cp["KB"] = {
            "known_dbs": "|".join(self.known_dbs),
            "active_db": self.db.db_path if self.db else "",
        }
        try:
            os.makedirs(os.path.dirname(self._cfg_path()), exist_ok=True)
            with open(self._cfg_path(), "w", encoding="utf-8") as f:
                cp.write(f)
        except Exception:
            pass

    def _open_db(self, db_path: str) -> None:
        try:
            self.db = KnowledgeBaseDB(db_path)
        except SchemaVersionError as exc:
            DarkConfirmDialog("Версия базы не поддерживается", str(exc), ok_text="Понятно", parent=self).exec()
            return
        if db_path not in self.known_dbs:
            self.known_dbs.append(db_path)
        self._save_known_dbs()
        self.selected_tags.clear()
        self.negated_tags.clear()
        self.multi_select.clear()
        self.active_file_uuid = None
        self.intake_items = None
        self._reload_from_db()
        self.card_tag_priority = {g["uuid"]: idx for idx, g in enumerate(self.groups_cache)}
        meta = self.db.get_meta()
        try:
            ph = int(meta.get("preview_height", 160))
        except (TypeError, ValueError):
            ph = 160
        self._apply_preview_height(max(100, min(420, ph)), save_to_db=False)
        self._refresh_grid()

    def _remove_active_db_from_list(self) -> None:
        if not self.db:
            return
        cur = self.db.db_path
        self.known_dbs = [p for p in self.known_dbs if os.path.abspath(p) != os.path.abspath(cur)]
        if self.known_dbs:
            self._open_db(self.known_dbs[0])
            return
        self.db = None
        self._save_known_dbs()
        self.files_cache = []
        self.groups_cache = []
        self.subgroups_cache = []
        self.tags_cache = []
        self.tags_map = {}
        self.card_tag_priority = {}
        self.selected_tags.clear()
        self.negated_tags.clear()
        self.multi_select.clear()
        self.active_file_uuid = None
        self.intake_items = None
        self._refresh_all_ui()

    def _reload_from_db(self) -> None:
        if not self.db:
            return
        self.files_cache = self.db.get_all_files()
        self.groups_cache, self.subgroups_cache, self.tags_cache = self.db.get_tag_tree()
        self.tags_map = {t["uuid"]: t for t in self.tags_cache}
        self._refresh_all_ui()

    # ── UI Construction ──────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self.setStyleSheet(
            f"KnowledgeBaseModule {{ background: {BG_MAIN}; color: {TEXT_PRIMARY}; }} "
            f"{SCROLLBAR_QSS} {COMBO_COMPACT_QSS}"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Верхняя шапка
        top = QFrame()
        top.setFixedHeight(44)
        top.setStyleSheet(f"QFrame {{ background: {BG_PANEL}; border-bottom: 1px solid {BORDER_DEFAULT}; }}")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(56, 4, 12, 4)  # 56px слева под кнопку меню ☰
        tl.setSpacing(8)

        self.lbl_title = QLabel("База знаний")
        self.lbl_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #fff; border: none;")
        tl.addWidget(self.lbl_title)

        self.type_btns: Dict[str, QPushButton] = {}
        self.btn_type_all = self._mk_pill("Все", self._toggle_all_types)
        tl.addWidget(self.btn_type_all)
        for key, title in [("image", "📷 Фото"), ("video", "🎬 Видео"), ("audio", "🎵 Аудио"), ("other", "📄 Прочие")]:
            b = self._mk_pill(title, lambda _=False, k=key: self._toggle_type(k))
            self.type_btns[key] = b
            tl.addWidget(b)

        self.btn_exts = self._mk_pill("Расширения ▾", self._open_ext_dialog)
        tl.addWidget(self.btn_exts)
        tl.addStretch()

        self.btn_focus_mode = self._mk_pill("🖥 Чистая галерея (Tab)", self._toggle_focus_mode)
        tl.addWidget(self.btn_focus_mode)
        self.btn_pc_alias = self._mk_pill("💻 ПК", self._edit_pc_alias)
        tl.addWidget(self.btn_pc_alias)
        self.btn_journal = self._mk_pill("📜 Журнал", self._open_journal)
        tl.addWidget(self.btn_journal)
        root.addWidget(top)

        # 2. Рабочая область: 3 колонки (левая фикс, центр + правая через QSplitter)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # Левая панель
        self.left_scroll = QScrollArea()
        self.left_scroll.setFixedWidth(328)
        self.left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.left_scroll.setWidgetResizable(True)
        self.left_scroll.setStyleSheet(f"QScrollArea {{ background: #202023; border: none; border-right: 1px solid {BORDER_DEFAULT}; }}")
        left_inner = QWidget()
        left_inner.setMinimumWidth(0)
        left_inner.setStyleSheet("background: #202023;")
        self.left_lay = QVBoxLayout(left_inner)
        self.left_lay.setContentsMargins(8, 8, 8, 8)
        self.left_lay.setSpacing(8)
        self._build_left_cards()
        self.left_lay.addStretch()
        self.left_scroll.setWidget(left_inner)
        body.addWidget(self.left_scroll)

        # Сплиттер для Центра + Правой колонки (чтобы правая колонка тянулась!)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setStyleSheet("QSplitter::handle { background: #2d2d32; width: 4px; }")

        # Центральная зона
        center_w = QWidget()
        center_w.setStyleSheet("background: #18181a;")
        cl = QVBoxLayout(center_w)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        # Многострочный тулбар-конструктор поиска и фильтров
        qbar = QFrame()
        qbar.setStyleSheet(f"QFrame {{ background: #1c1c20; border-bottom: 1px solid {BORDER_DEFAULT}; }}")
        ql = QVBoxLayout(qbar)
        ql.setContentsMargins(10, 6, 10, 6)
        ql.setSpacing(5)

        qrow1 = QHBoxLayout()
        qrow1.setSpacing(6)
        search_wrap = QWidget()
        search_wrap.setFixedWidth(240)
        swl = QHBoxLayout(search_wrap)
        swl.setContentsMargins(0, 0, 0, 0)
        swl.setSpacing(2)
        self.inp_search = QLineEdit()
        self.inp_search.setPlaceholderText("🔍 Текст или #хэштег...")
        self.inp_search.setStyleSheet(SEARCH_INPUT_QSS)
        self.inp_search.textChanged.connect(self._on_search_changed)
        self.btn_clear_search = QPushButton("✕")
        self.btn_clear_search.setFixedSize(24, 24)
        self.btn_clear_search.setVisible(False)
        self.btn_clear_search.setStyleSheet("background: #3f3f46; color: #fff; border: none; border-radius: 4px;")
        self.btn_clear_search.clicked.connect(self._clear_search)
        swl.addWidget(self.inp_search)
        swl.addWidget(self.btn_clear_search)
        qrow1.addWidget(search_wrap)

        self.btn_logic = self._mk_pill("Логика: И", self._toggle_tag_logic)
        qrow1.addWidget(self.btn_logic)

        self.chips_wrap = QWidget()
        self.chips_flow = FlowLayout(self.chips_wrap, margin=0, spacing=5)
        qrow1.addWidget(self.chips_wrap, 1)

        qrow1.addWidget(self._mk_pill("💾 Сохранить", self._save_current_filter))
        self.btn_reset_all = self._mk_pill("🧹 Сбросить все", self._reset_all_filters)
        qrow1.addWidget(self.btn_reset_all)
        ql.addLayout(qrow1)

        self.hashtag_suggest_list = QListWidget()
        self.hashtag_suggest_list.setMaximumHeight(110)
        self.hashtag_suggest_list.setVisible(False)
        self.hashtag_suggest_list.setStyleSheet(
            f"QListWidget {{ background: #252529; color: {TEXT_PRIMARY}; border: 1px solid #3b82f6; border-radius: 5px; }}"
        )
        self.hashtag_suggest_list.itemClicked.connect(self._pick_hashtag_item)
        ql.addWidget(self.hashtag_suggest_list)
        cl.addWidget(qbar)

        # Тулбар сортировки и видов
        gtb = QFrame()
        gtb.setStyleSheet(f"QFrame {{ background: #202022; border-bottom: 1px solid {BORDER_DEFAULT}; }}")
        gtbl = QHBoxLayout(gtb)
        gtbl.setContentsMargins(10, 5, 10, 5)
        gtbl.setSpacing(6)

        btn_prev = self._mk_pill("", lambda: self._step_file(-1))
        btn_prev.setIcon(QIcon(self._icon_path("move-left.svg")))
        btn_prev.setIconSize(QSize(13, 13))
        btn_prev.setFixedWidth(28)
        btn_next = self._mk_pill("", lambda: self._step_file(1))
        btn_next.setIcon(QIcon(self._icon_path("move-right.svg")))
        btn_next.setIconSize(QSize(13, 13))
        btn_next.setFixedWidth(28)
        gtbl.addWidget(btn_prev)
        gtbl.addWidget(btn_next)
        self.lbl_count = QLabel("Найдено: 0")
        self.lbl_count.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11.5px; border: none;")
        gtbl.addWidget(self.lbl_count)
        gtbl.addWidget(self._mk_pill("Все", self._select_all_filtered))
        self.btn_clear_sel = self._mk_pill("Снять", self._clear_multi_select)
        self.btn_clear_sel.setVisible(False)
        gtbl.addWidget(self.btn_clear_sel)

        self.cb_sort = StyledComboBox(height=26)
        self.cb_sort.setSizeAdjustPolicy(StyledComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cb_sort.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.cb_sort.setToolTip("Сортировка файлов")
        self.cb_sort.setStyleSheet(
            "QComboBox { background: #2c2c32; color: #e5e7eb; border: 1px solid #42424b; border-radius: 5px; "
            "padding: 2px 24px 2px 8px; font-size: 11.5px; min-width: 0; } "
            "QComboBox:hover { background: #383842; color: #ffffff; } "
            "QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 20px; border: none; background: transparent; }"
        )
        for val, lbl in [
            ("name_asc", "Имя (А → Я)"),
            ("name_desc", "Имя (Я → А)"),
            ("date_desc", "Дата (новые)"),
            ("date_asc", "Дата (старые)"),
            ("size_desc", "Размер (большие)"),
            ("size_asc", "Размер (маленькие)"),
            ("rating_desc", "Оценка ★"),
            ("status_asc", "Статус"),
        ]:
            self.cb_sort.addItem(lbl, val)
        self.cb_sort.currentIndexChanged.connect(self._on_sort_changed)
        gtbl.addWidget(self.cb_sort)

        gtbl.addStretch()
        self.btn_quick_prev = self._mk_pill("👁 Предпросмотр (F1)", self._toggle_quick_preview)
        gtbl.addWidget(self.btn_quick_prev)
        self.btn_view_grid = self._mk_pill("Плитка", lambda: self._set_view_mode("grid"))
        self.btn_view_grid.setIcon(QIcon(self._icon_path("view_grid.svg")))
        self.btn_view_grid.setIconSize(QSize(13, 13))
        self.btn_view_table = self._mk_pill("Таблица", lambda: self._set_view_mode("table"))
        self.btn_view_table.setIcon(QIcon(self._icon_path("view_list.svg")))
        self.btn_view_table.setIconSize(QSize(13, 13))
        self.btn_view_lightbox = self._mk_pill("🖼 Лайтбокс", lambda: self._set_view_mode("lightbox"))
        gtbl.addWidget(self.btn_view_grid)
        gtbl.addWidget(self.btn_view_table)
        gtbl.addWidget(self.btn_view_lightbox)
        cl.addWidget(gtb)

        # Инфо-полоса режима («Просмотр и поиск» ↔ «Режим разбора»)
        self.intake_strip = QFrame()
        self.intake_strip.setStyleSheet("QFrame { background: #1c2229; border-bottom: 1px solid #2d3748; }")
        isl = QHBoxLayout(self.intake_strip)
        isl.setContentsMargins(12, 5, 12, 5)
        self.lbl_intake = QLabel("🔍 Режим просмотра и поиска по БД • Перетащите файлы или папку сюда для разметки")
        self.lbl_intake.setStyleSheet("color: #93c5fd; font-size: 11.5px; border: none;")
        isl.addWidget(self.lbl_intake)
        isl.addStretch()
        self.btn_add_intake = self._mk_pill("+ Выбрать файлы на разбор...", self._pick_files_for_intake)
        isl.addWidget(self.btn_add_intake)
        self.btn_exit_intake = self._mk_pill("✖ Завершить разбор", self._exit_intake_mode)
        self.btn_exit_intake.setVisible(False)
        isl.addWidget(self.btn_exit_intake)
        cl.addWidget(self.intake_strip)

        # Область сетки / таблицы
        self.grid_scroll = QScrollArea()
        self.grid_scroll.setWidgetResizable(True)
        self.grid_scroll.setStyleSheet("QScrollArea { background: #18181a; border: none; }")
        self.grid_container = QWidget()
        self.grid_container.setStyleSheet("background: #18181a;")
        self.grid_flow = FlowLayout(self.grid_container, margin=12, spacing=10)
        self.grid_scroll.setWidget(self.grid_container)

        self.table_view = QTableWidget(0, 6)
        self.table_view.setHorizontalHeaderLabels(["Имя", "Статус", "Размер", "Дата", "★", "#Хэштеги"])
        self.table_view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table_view.setVisible(False)
        self.table_view.setStyleSheet(f"QTableWidget {{ background: #18181a; color: {TEXT_PRIMARY}; gridline-color: #2d2d32; }}")
        self.table_view.cellClicked.connect(self._on_table_cell_clicked)
        self.table_view.cellDoubleClicked.connect(self._on_table_cell_dbl)

        self.lightbox_view = KBLightboxWidget(self)
        self.lightbox_view.setVisible(False)
        self.lightbox_view.file_selected.connect(self._on_lightbox_file_selected)
        self.lightbox_view.export_finished.connect(self._on_lightbox_export_finished)

        cl.addWidget(self.grid_scroll, 1)
        cl.addWidget(self.table_view, 1)
        cl.addWidget(self.lightbox_view, 1)

        # Нижняя панель пагинации
        self.pager_bar = QFrame()
        self.pager_bar.setStyleSheet(f"QFrame {{ background: #1c1c20; border-top: 1px solid {BORDER_DEFAULT}; }}")
        pgl = QHBoxLayout(self.pager_bar)
        pgl.setContentsMargins(10, 4, 10, 4)
        pgl.setSpacing(6)
        self.lbl_pager = QLabel("Страница 1 из 1")
        self.lbl_pager.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11.5px; border: none;")
        self.btn_prev_page = self._mk_mini_pill("◀ Назад", lambda: self._change_page(-1))
        self.btn_next_page = self._mk_mini_pill("Вперёд ▶", lambda: self._change_page(1))
        self.cb_page_size = StyledComboBox()
        for ps in (50, 100, 200):
            self.cb_page_size.addItem(f"{ps} / стр", ps)
        idx_100 = self.cb_page_size.findData(100)
        if idx_100 >= 0:
            self.cb_page_size.setCurrentIndex(idx_100)
        self.cb_page_size.currentIndexChanged.connect(self._on_page_size_changed)
        pgl.addWidget(self.lbl_pager)
        pgl.addStretch()
        pgl.addWidget(self.btn_prev_page)
        pgl.addWidget(self.btn_next_page)
        pgl.addWidget(self.cb_page_size)
        cl.addWidget(self.pager_bar)

        self.splitter.addWidget(center_w)

        # Правая панель (растягиваемая)
        self.right_scroll = QScrollArea()
        self.right_scroll.setMinimumWidth(420)
        self.right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setStyleSheet(f"QScrollArea {{ background: {BG_PANEL}; border: none; }}")
        right_inner = QWidget()
        right_inner.setMinimumWidth(0)
        right_inner.setStyleSheet(f"background: {BG_PANEL};")
        self.right_lay = QVBoxLayout(right_inner)
        self.right_lay.setContentsMargins(10, 10, 10, 10)
        self.right_lay.setSpacing(8)
        self._build_right_panel()
        self.right_lay.addStretch()
        self.right_scroll.setWidget(right_inner)
        self.splitter.addWidget(self.right_scroll)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([720, 440])

        body.addWidget(self.splitter, 1)
        root.addLayout(body, 1)

    def _icon_path(self, filename: str) -> str:
        return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "icons", filename)

    def _mk_pill(self, text: str, slot) -> QPushButton:
        b = make_design_pill(text, "default")
        b.clicked.connect(slot)
        return b

    def _mk_mini_pill(self, text: str, slot, tooltip: str = "") -> QPushButton:
        b = make_design_pill(text, "mini", tooltip=tooltip)
        b.clicked.connect(slot)
        return b

    def _mk_left_card(
        self, title: str, buttons: List[QPushButton], drop_mode: Optional[str] = None, on_drop=None
    ) -> Tuple[QFrame, QVBoxLayout]:
        if drop_mode and on_drop:
            card = _DropCardFrame(drop_mode, on_drop)
        else:
            card = QFrame()
            card.setStyleSheet(f"QFrame {{ background: {BG_PANEL}; border: 1px solid #35353a; border-radius: 8px; }}")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        hdr = QHBoxLayout()
        lbl = QLabel(title.upper())
        lbl.setStyleSheet("color: #3b82f6; font-size: 10.5px; font-weight: bold; border: none; background: transparent;")
        hdr.addWidget(lbl)
        hdr.addStretch()
        for b in buttons:
            hdr.addWidget(b)
        lay.addLayout(hdr)
        self.left_lay.addWidget(card)
        return card, lay

    def _build_left_cards(self) -> None:
        # 1. База знаний (.mkdb)
        b_open = self._mk_mini_pill("Открыть", self._open_existing_db, "Открыть существующую базу .mkdb")
        b_new = self._mk_mini_pill("+ Новая", self._create_new_db, "Создать новую базу .mkdb")
        b_ed = self._mk_mini_pill("БД", self._open_db_editor, "Редактор базы данных")
        b_ed.setIcon(AppContext.get_cached_icon("pencil-color.svg"))
        b_ed.setIconSize(QSize(12, 12))
        _, l_db = self._mk_left_card(
            "База (.mkdb)", [b_open, b_new, b_ed],
            drop_mode="mkdb", on_drop=lambda paths: self._open_db(paths[0]),
        )
        db_row = QHBoxLayout()
        db_row.setSpacing(4)
        self.cb_db = StyledComboBox()
        self.cb_db.setMinimumWidth(0)
        self.cb_db.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cb_db.currentIndexChanged.connect(self._on_db_combo_changed)
        self.btn_remove_db = self._mk_mini_pill("×", self._remove_active_db_from_list, "Убрать базу из списка (файл на диске сохранится)")
        self.btn_remove_db.setFixedSize(26, 26)
        db_row.addWidget(self.cb_db, 1)
        db_row.addWidget(self.btn_remove_db)
        l_db.addLayout(db_row)

        self.lbl_db_note = QLabel("")
        self.lbl_db_note.setWordWrap(True)
        self.lbl_db_note.setStyleSheet(
            "color: #9ca3af; font-size: 11px; background: #1e1e21; border: 1px solid #323238; border-radius: 5px; padding: 5px 7px;"
        )
        l_db.addWidget(self.lbl_db_note)
        hint_db = QLabel("⬇ Перетащите файл .mkdb для переключения")
        hint_db.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint_db.setStyleSheet("color: #7c8591; font-size: 10px; border: 1px dashed #3f3f46; border-radius: 4px; padding: 3px; background: rgba(255,255,255,5);")
        l_db.addWidget(hint_db)

        # 2. Где искать файлы из БД
        b_scan = self._mk_mini_pill("Скан", self._scan_db_locations, "Просканировать папки")
        b_relink = self._mk_mini_pill("Найти", self._scan_and_relink, "Поиск перемещённых файлов")
        b_add_dir = self._mk_mini_pill("+ Папка", self._add_scope_folder, "Добавить папку поиска")
        _, l_sc = self._mk_left_card(
            "Папки поиска", [b_scan, b_relink, b_add_dir],
            drop_mode="dirs", on_drop=self._on_drop_scope_folders,
        )
        self.roots_lay = QVBoxLayout()
        self.roots_lay.setSpacing(3)
        l_sc.addLayout(self.roots_lay)
        hint_dir = QLabel("⬇ Перетащите папку поиска сюда")
        hint_dir.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint_dir.setStyleSheet("color: #7c8591; font-size: 10px; border: 1px dashed #3f3f46; border-radius: 4px; padding: 3px; background: rgba(255,255,255,5);")
        l_sc.addWidget(hint_dir)

        # 3. Физический статус (БД и ПК)
        self.btn_toggle_statuses = self._mk_mini_pill("Скрыть все", self._toggle_all_statuses)
        _, l_st = self._mk_left_card("Статус (БД и ПК)", [self.btn_toggle_statuses])
        self.statuses_lay = QVBoxLayout()
        self.statuses_lay.setSpacing(4)
        l_st.addLayout(self.statuses_lay)

        # 3.5. Фильтр заполненности атрибутов (Все / Есть / Нет)
        _, l_attr = self._mk_left_card("Разметка (атрибуты)", [self._mk_mini_pill("Сброс", self._reset_attr_filters)])
        self.attr_btns: Dict[str, Dict[str, QPushButton]] = {}
        for key, title in [("tags", "Теги"), ("date", "Дата"), ("desc", "Заметка")]:
            arow = QHBoxLayout()
            arow.setSpacing(4)
            lbl_a = QLabel(title)
            lbl_a.setStyleSheet("color: #d1d5db; font-size: 11.5px; border: none; background: transparent;")
            arow.addWidget(lbl_a, 1)
            seg_map: Dict[str, QPushButton] = {}
            for mode, m_lbl in [("all", "Все"), ("has", "Есть"), ("none", "Нет")]:
                b = QPushButton(m_lbl)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setFixedHeight(24)
                b.clicked.connect(lambda _=False, ak=key, am=mode: self._set_attr_filter(ak, am))
                seg_map[mode] = b
                arow.addWidget(b)
            self.attr_btns[key] = seg_map
            l_attr.addLayout(arow)
        self._refresh_attr_buttons()

        # 4. Фильтр по тегам (ЛКМ = выбрать, ПКМ = НЕ)
        _, l_ft = self._mk_left_card("Фильтр по тегам", [])
        self.left_tags_wrap = QWidget()
        self.left_tags_flow = FlowLayout(self.left_tags_wrap, margin=0, spacing=4)
        l_ft.addWidget(self.left_tags_wrap)

        # 5. Оценка ★
        _, l_rt = self._mk_left_card("Оценка (звёзды)", [self._mk_mini_pill("Сброс", self._reset_rating_filter)])
        rrow = QHBoxLayout()
        rrow.setSpacing(3)
        self.cb_rating_op = StyledComboBox(height=24)
        self.cb_rating_op.setSizeAdjustPolicy(StyledComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cb_rating_op.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.cb_rating_op.setStyleSheet(
            "QComboBox { background: #333333; color: #e5e7eb; border: 1px solid #4b4b4b; border-radius: 4px; "
            "padding: 2px 22px 2px 8px; font-size: 12px; min-width: 0; } "
            "QComboBox:hover { background: #404044; color: #ffffff; } "
            "QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 18px; border: none; background: transparent; }"
        )
        for op, sym in [(">=", "≥"), ("=", "="), ("<=", "≤"), (">", ">"), ("<", "<")]:
            self.cb_rating_op.addItem(sym, op)
        self.cb_rating_op.currentIndexChanged.connect(self._on_rating_op_changed)
        rrow.addWidget(self.cb_rating_op)
        self.filter_stars = DesignStarRating(0, 5, star_size=16, interactive=True)
        self.filter_stars.star_clicked.connect(self._set_rating_star_filter)
        rrow.addWidget(self.filter_stars)
        rrow.addStretch()
        self.btn_no_rating = self._mk_mini_pill("Без ★", self._toggle_no_rating)
        rrow.addWidget(self.btn_no_rating)
        l_rt.addLayout(rrow)

        # 6. Фильтр по дате (простой по умолчанию + кнопка Расширенный)
        _, l_dt = self._mk_left_card(
            "Фильтр по дате",
            [
                self._mk_mini_pill("Сегодня", lambda: self._set_quick_day(0)),
                self._mk_mini_pill("Вчера", lambda: self._set_quick_day(1)),
                self._mk_mini_pill("Все", self._reset_date_filter),
            ],
        )
        dt_top = QHBoxLayout()
        dt_top.setSpacing(4)
        self.cb_year = StyledComboBox()
        self.cb_year.setMinimumWidth(0)
        self.cb_year.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cb_year.currentIndexChanged.connect(self._on_year_changed)
        self.btn_adv_date = self._mk_mini_pill("⚙ Расширенный ▾", self._toggle_adv_date, "Выбор типа даты, месяца/дня и диапазона")
        dt_top.addWidget(self.cb_year, 1)
        dt_top.addWidget(self.btn_adv_date)
        l_dt.addLayout(dt_top)

        self.adv_date_box = QWidget()
        adv_l = QVBoxLayout(self.adv_date_box)
        adv_l.setContentsMargins(0, 4, 0, 0)
        adv_l.setSpacing(4)
        self.cb_date_field = StyledComboBox()
        self.cb_date_field.setMinimumWidth(0)
        self.cb_date_field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cb_date_field.addItem("Дата события (ручная)", "event")
        self.cb_date_field.addItem("Дата добавления в БД", "added")
        self.cb_date_field.addItem("Дата файла (EXIF/mtime)", "file")
        self.cb_date_field.currentIndexChanged.connect(self._on_date_field_changed)
        adv_l.addWidget(self.cb_date_field)

        d_row = QHBoxLayout()
        d_row.setSpacing(4)
        self.cb_month = StyledComboBox()
        self.cb_day = StyledComboBox()
        for cb in (self.cb_month, self.cb_day):
            cb.setMinimumWidth(0)
            cb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cb_month.currentIndexChanged.connect(self._on_month_changed)
        self.cb_day.currentIndexChanged.connect(self._on_day_changed)
        d_row.addWidget(self.cb_month, 1)
        d_row.addWidget(self.cb_day, 1)
        adv_l.addLayout(d_row)

        rng_row = QHBoxLayout()
        rng_row.setSpacing(4)
        self.inp_date_from = DesignDateEdit("От даты")
        self.inp_date_from.setMinimumWidth(0)
        self.inp_date_to = DesignDateEdit("До даты")
        self.inp_date_to.setMinimumWidth(0)
        self.inp_date_from.dateChanged.connect(lambda _d: self._on_date_range_changed())
        self.inp_date_to.dateChanged.connect(lambda _d: self._on_date_range_changed())
        rng_row.addWidget(self.inp_date_from, 1)
        rng_row.addWidget(self.inp_date_to, 1)
        adv_l.addLayout(rng_row)
        self.adv_date_box.setVisible(False)
        l_dt.addWidget(self.adv_date_box)

        # 6. Пользовательские фильтры
        _, l_sf = self._mk_left_card("Пользовательские фильтры", [])
        self.saved_filters_wrap = QWidget()
        self.saved_filters_flow = FlowLayout(self.saved_filters_wrap, margin=0, spacing=5)
        l_sf.addWidget(self.saved_filters_wrap)

    def _build_right_panel(self) -> None:
        # Карточка инспектора
        self.inspector_card = QFrame()
        self.inspector_card.setStyleSheet(f"QFrame {{ background: #202023; border: 1px solid {BORDER_DEFAULT}; border-radius: 6px; }}")
        il = QVBoxLayout(self.inspector_card)
        il.setContentsMargins(8, 8, 8, 8)
        il.setSpacing(6)

        self.lbl_prev_img = QLabel()
        self.lbl_prev_img.setFixedHeight(self.preview_height)
        self.lbl_prev_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_prev_img.setStyleSheet("background: #111; border-radius: 5px; border: none;")
        il.addWidget(self.lbl_prev_img)

        self.prev_splitter = _PreviewSplitterHandle(lambda: self.preview_height, self)
        self.prev_splitter.resized.connect(lambda h: self._apply_preview_height(h, save_to_db=False))
        self.prev_splitter.resize_finished.connect(lambda h: self._apply_preview_height(h, save_to_db=True))
        il.addWidget(self.prev_splitter)

        self.lbl_insp_name = QLabel("Выберите файл")
        self.lbl_insp_name.setWordWrap(True)
        self.lbl_insp_name.setStyleSheet("font-weight: bold; font-size: 12.5px; color: #fff; border: none;")
        il.addWidget(self.lbl_insp_name)

        self.lbl_insp_meta = QLabel("")
        self.lbl_insp_meta.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; border: none;")
        il.addWidget(self.lbl_insp_meta)

        # Звёзды + действия
        act_row = QHBoxLayout()
        act_row.setSpacing(3)
        self.insp_stars = DesignStarRating(0, 5, star_size=18, interactive=True)
        self.insp_stars.star_clicked.connect(self._set_target_rating)
        act_row.addWidget(self.insp_stars)
        btn_clr_r = self._mk_mini_pill("×", lambda: self._set_target_rating(0), "Сбросить оценку")
        btn_clr_r.setFixedSize(22, 22)
        act_row.addWidget(btn_clr_r)
        act_row.addStretch()
        self.btn_copy_file = self._mk_mini_pill("В буфер", self._copy_active_file, "Копировать файл в буфер обмена")
        self.btn_copy_file.setIcon(AppContext.get_cached_icon("file.svg"))
        self.btn_copy_file.setIconSize(QSize(12, 12))
        self.btn_reveal_file = self._mk_mini_pill("", self._reveal_active_file, "Показать в папке")
        self.btn_reveal_file.setIcon(QIcon(self._icon_path("folder-color.svg")))
        self.btn_reveal_file.setIconSize(QSize(13, 13))
        self.btn_reveal_file.setFixedWidth(28)
        self.btn_skip_file = self._mk_mini_pill("Скрыть", self._exclude_active_file, "Исключить из текущей выборки")
        self.btn_del_from_db = self._mk_mini_pill("Из БД", self._delete_active_from_db, "Удалить запись из БД")
        self.btn_del_from_db.setIcon(QIcon(self._icon_path("trash-color.svg")))
        self.btn_del_from_db.setIconSize(QSize(12, 12))
        self.btn_del_from_db.setStyleSheet("background: #451a1a; color: #fca5a5; border: 1px solid #7f1d1d; border-radius: 4px; padding: 2px 6px; font-size: 11px;")
        for b in (self.btn_copy_file, self.btn_reveal_file, self.btn_skip_file, self.btn_del_from_db):
            act_row.addWidget(b)
        il.addLayout(act_row)

        # Каскадная дата события + кнопка "Из файла"
        dt_box = QHBoxLayout()
        dt_box.setSpacing(4)
        self.cb_ev_year = StyledComboBox()
        self.cb_ev_month = StyledComboBox()
        self.cb_ev_day = StyledComboBox()
        ev_combo_qss = (
            "QComboBox { background: #333333; color: #cccccc; border: 1px solid #4b4b4b; border-radius: 4px; "
            "padding: 3px 26px 3px 10px; font-size: 11.5px; min-height: 22px; } "
            "QComboBox:hover { background: #404044; color: #ffffff; } "
            "QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 20px; border: none; background: transparent; }"
        )
        for cb in (self.cb_ev_year, self.cb_ev_month, self.cb_ev_day):
            cb.setSizeAdjustPolicy(StyledComboBox.SizeAdjustPolicy.AdjustToContents)
            cb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            cb.setStyleSheet(ev_combo_qss)
        self.cb_ev_year.currentIndexChanged.connect(self._on_ev_year_changed)
        self.cb_ev_month.currentIndexChanged.connect(self._on_ev_month_changed)
        self.cb_ev_day.currentIndexChanged.connect(self._on_ev_day_changed)
        dt_box.addWidget(self.cb_ev_year)
        dt_box.addWidget(self.cb_ev_month)
        dt_box.addWidget(self.cb_ev_day)
        dt_box.addStretch()
        dt_box.addWidget(self._mk_mini_pill("Из файла", self._copy_date_from_file_btn, "Взять дату из EXIF / файла"))
        btn_clr_dt = self._mk_mini_pill("×", self._clear_target_date, "Очистить дату")
        btn_clr_dt.setFixedSize(22, 22)
        dt_box.addWidget(btn_clr_dt)
        il.addLayout(dt_box)

        self.desc_edit = DescTextEdit()
        self.desc_edit.hashtag_clicked.connect(self._toggle_search_hashtag)
        self.desc_edit.editing_committed.connect(self._save_active_description)
        il.addWidget(self.desc_edit)
        self.right_lay.addWidget(self.inspector_card)

        # Блок тегов (2 главных режима: Фильтр | Назначение)
        tag_box = QFrame()
        tag_box.setStyleSheet(f"QFrame {{ background: #202023; border: 1px solid {BORDER_DEFAULT}; border-radius: 6px; }}")
        tl = QVBoxLayout(tag_box)
        tl.setContentsMargins(8, 8, 8, 8)
        tl.setSpacing(6)

        hdr_t = QHBoxLayout()
        lbl_at = QLabel("НАЗНАЧЕНИЕ ТЕГОВ")
        lbl_at.setStyleSheet("color: #22c55e; font-size: 10.5px; font-weight: bold; border: none;")
        hdr_t.addWidget(lbl_at)
        hdr_t.addStretch()
        self.btn_collapse_all_groups = self._mk_mini_pill("Свернуть все", self._toggle_all_groups)
        hdr_t.addWidget(self.btn_collapse_all_groups)
        tl.addLayout(hdr_t)

        self.assigned_wrap = QWidget()
        self.assigned_flow = FlowLayout(self.assigned_wrap, margin=0, spacing=4)
        tl.addWidget(self.assigned_wrap)

        self.lbl_rec_title = QLabel("✨ Рекомендуемые:")
        self.lbl_rec_title.setStyleSheet("color: #93c5fd; font-size: 11px; border: none;")
        self.rec_wrap = QWidget()
        self.rec_flow = FlowLayout(self.rec_wrap, margin=0, spacing=4)
        tl.addWidget(self.lbl_rec_title)
        tl.addWidget(self.rec_wrap)

        self.inp_quick_tag = QLineEdit()
        self.inp_quick_tag.setPlaceholderText("⚡ Быстрый поиск тега (Ctrl+T) + Enter...")
        self.inp_quick_tag.setStyleSheet(SEARCH_INPUT_QSS)
        self.inp_quick_tag.textChanged.connect(lambda _t: self._refresh_right_panel())
        self.inp_quick_tag.returnPressed.connect(self._on_quick_tag_enter)
        tl.addWidget(self.inp_quick_tag)

        self.btn_new_group = self._mk_pill("+ Новая группа тегов", lambda: self._open_entity_builder("group", None))
        tl.addWidget(self.btn_new_group)

        self.groups_lay = QVBoxLayout()
        self.groups_lay.setSpacing(6)
        tl.addLayout(self.groups_lay)
        self.right_lay.addWidget(tag_box)

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("F1"), self, activated=self._toggle_quick_preview)
        QShortcut(QKeySequence("Tab"), self, activated=self._toggle_focus_mode)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=lambda: self.inp_quick_tag.setFocus())
        QShortcut(QKeySequence("I"), self, activated=self._shortcut_toggle_lb_overlay)
        QShortcut(QKeySequence("Ctrl+A"), self, activated=self._shortcut_select_all)
        QShortcut(QKeySequence("Left"), self, activated=lambda: self._step_file_if_no_input(-1))
        QShortcut(QKeySequence("Right"), self, activated=lambda: self._step_file_if_no_input(1))
        for n in range(6):
            QShortcut(QKeySequence(str(n)), self, activated=lambda num=n: self._shortcut_rating(num))

    def _shortcut_toggle_lb_overlay(self) -> None:
        if not self._focus_in_text_input() and self.view_mode == "lightbox":
            self.lightbox_view.toggle_overlay()

    def _focus_in_text_input(self) -> bool:
        fw = QApplication.focusWidget()
        return isinstance(fw, (QLineEdit, DescTextEdit))

    def _shortcut_select_all(self) -> None:
        if not self._focus_in_text_input():
            self._select_all_filtered()

    def _step_file_if_no_input(self, delta: int) -> None:
        if not self._focus_in_text_input():
            self._step_file(delta)

    def _shortcut_rating(self, rating: int) -> None:
        if not self._focus_in_text_input():
            self._set_target_rating(rating)

    # ── Drag & Drop ──────────────────────────────────────────────────────────
    def _on_drop_scope_folders(self, folders: List[str]) -> None:
        if not self.db:
            return
        for folder in folders:
            self.db.add_pc_root(folder)
        self._refresh_left_panel()
        self._scan_db_locations()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not urls:
            return
        mkdbs = [p for p in urls if p.lower().endswith(".mkdb")]
        if mkdbs:
            self._open_db(mkdbs[0])
            return
        self._start_intake_paths(urls)

    def _require_active_db(self) -> bool:
        if self.db is not None:
            return True
        DarkConfirmDialog(
            "База знаний не выбрана",
            "Чтобы добавлять файлы на разбор, сначала откройте существующую базу знаний (.mkdb) или создайте новую в левой панели.",
            ok_text="Понятно",
            parent=self,
        ).exec()
        return False

    def _pick_files_for_intake(self) -> None:
        if not self._require_active_db():
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Выберите файлы для разметки", "", "Все файлы (*.*)")
        if files:
            self._start_intake_paths(files)

    def _start_intake_paths(self, paths: List[str]) -> None:
        if not self._require_active_db():
            return
        w = KBIntakeWorker(paths, self)
        w.finished_items.connect(self._on_intake_finished)
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _on_intake_finished(self, items: List[Dict[str, Any]], offline_cnt: int) -> None:
        if not items:
            return
        if offline_cnt > 0:
            DarkConfirmDialog(
                "Облачные файлы (OFFLINE)",
                f"Обнаружено {offline_cnt} файлов со статусом «только в облаке». Для них не вычислялся хэш, чтобы не запускать фоновое скачивание.",
                ok_text="Понятно",
                parent=self,
            ).exec()

        by_hash = {f["fast_hash"]: f for f in self.files_cache if f.get("fast_hash")}
        intake_list = []
        for it in items:
            matched = by_hash.get(it["fast_hash"]) if it.get("fast_hash") else None
            if matched:
                intake_list.append(matched)
            else:
                it.setdefault("uuid", "")
                it.setdefault("rating", 0)
                it.setdefault("event_year", "")
                it.setdefault("event_month", "")
                it.setdefault("event_day", "")
                it.setdefault("description", "")
                it.setdefault("tags", [])
                it.setdefault("status", "active")
                it.setdefault("added_at", datetime.now().strftime("%Y-%m-%d"))
                intake_list.append(it)
        self.intake_items = intake_list
        self.active_file_uuid = intake_list[0].get("uuid") or intake_list[0].get("full_path")
        self.multi_select.clear()
        self._refresh_all_ui()

    def _exit_intake_mode(self) -> None:
        if self.intake_items is None:
            return
        unmarked = [
            f for f in self.intake_items
            if not f.get("uuid") and not f.get("tags") and not f.get("rating") and not f.get("description") and not f.get("event_year")
        ]
        if unmarked:
            dlg = DarkConfirmDialog(
                "Остались неразмечённые файлы",
                f"Неразмечённых файлов: {len(unmarked)}. Они не записаны в базу данных и не попадут в режим поиска.\n\nВыйти из режима разбора?",
                ok_text="Выйти в режим поиска",
                danger=True,
                parent=self,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
        self.intake_items = None
        self._reload_from_db()

    # ── Filtering & Sorting ──────────────────────────────────────────────────
    def _file_id(self, f: Dict[str, Any]) -> str:
        return f.get("uuid") or f.get("full_path", "")

    def _get_file_status(self, f: Dict[str, Any]) -> str:
        if not f.get("uuid"):
            return "new"
        if f.get("status") == "missing":
            return "not_found"
        return "found"

    def _get_date_parts(self, f: Dict[str, Any]) -> tuple:
        if self.date_field == "added":
            raw = (f.get("added_at") or "")[:10]
            p = raw.split("-")
            return (p[0] if len(p) > 0 else "", p[1] if len(p) > 1 else "", p[2] if len(p) > 2 else "")
        if self.date_field == "file":
            raw = (f.get("media_taken_at") or f.get("file_modified_at") or "")[:10]
            p = raw.split("-")
            return (p[0] if len(p) > 0 else "", p[1] if len(p) > 1 else "", p[2] if len(p) > 2 else "")
        return (f.get("event_year", ""), f.get("event_month", ""), f.get("event_day", ""))

    def _get_filtered_files(self, skip_tags: bool = False) -> List[Dict[str, Any]]:
        source = self.intake_items if self.intake_items is not None else self.files_cache
        out = []
        for f in source:
            if self.filter_mode == "types":
                if f.get("mime_type", "other") not in self.active_types:
                    continue
            else:
                if f.get("ext", "") not in self.active_exts:
                    continue
            if self._get_file_status(f) not in self.visible_statuses:
                continue

            if self.attr_filters["tags"] == "has" and not f.get("tags"):
                continue
            if self.attr_filters["tags"] == "none" and f.get("tags"):
                continue
            if self.attr_filters["date"] == "has" and not f.get("event_year"):
                continue
            if self.attr_filters["date"] == "none" and f.get("event_year"):
                continue
            has_desc = bool((f.get("description") or "").strip())
            if self.attr_filters["desc"] == "has" and not has_desc:
                continue
            if self.attr_filters["desc"] == "none" and has_desc:
                continue

            dy, dm, dd = self._get_date_parts(f)
            if self.year_filter != "all" and dy != self.year_filter:
                continue
            if self.month_filter != "all" and dm != self.month_filter:
                continue
            if self.day_filter != "all" and dd != self.day_filter:
                continue
            if self.date_from or self.date_to:
                if not dy:
                    continue
                f_start = f"{dy}-{dm or '01'}-{dd or '01'}"
                f_end = f"{dy}-{dm or '12'}-{dd or '31'}"
                if self.date_from and f_end < self.date_from:
                    continue
                if self.date_to and f_start > self.date_to:
                    continue

            r = int(f.get("rating", 0) or 0)
            if self.no_rating_only:
                if r != 0:
                    continue
            elif self.rating_star > 0:
                if r == 0:
                    continue
                if self.rating_op == "=" and r != self.rating_star:
                    continue
                if self.rating_op == ">=" and r < self.rating_star:
                    continue
                if self.rating_op == "<=" and r > self.rating_star:
                    continue
                if self.rating_op == ">" and r <= self.rating_star:
                    continue
                if self.rating_op == "<" and r >= self.rating_star:
                    continue

            if self.search_text.strip():
                terms = [t.lower() for t in self.search_text.strip().split() if t]
                tn = " ".join((self.tags_map.get(tid, {}).get("name", "")).lower() for tid in f.get("tags", []))
                hay = f"{f.get('file_name', '').lower()} {f.get('description', '').lower()} {tn}"
                if any(term not in hay for term in terms):
                    continue

            if not skip_tags:
                ftags = set(f.get("tags", []))
                if any(tid in ftags for tid in self.negated_tags):
                    continue
                fhtags = {h.lower() for h in extract_hashtags(f.get("description", ""))}
                if any(nh.lower() in fhtags for nh in self.negated_hashtags):
                    continue
                checks = [tid in ftags for tid in self.selected_tags] + [h.lower() in fhtags for h in self.selected_hashtags]
                if checks:
                    if self.tag_logic == "AND" and not all(checks):
                        continue
                    if self.tag_logic == "OR" and not any(checks):
                        continue
            out.append(f)

        st_order = {"new": 0, "found": 1, "not_found": 2}
        rev = self.sort_dir == "desc"
        if self.sort_by == "status":
            out.sort(key=lambda x: st_order.get(self._get_file_status(x), 9), reverse=rev)
        elif self.sort_by == "type":
            out.sort(key=lambda x: (x.get("mime_type", ""), x.get("file_name", "")), reverse=rev)
        elif self.sort_by == "name":
            out.sort(key=lambda x: x.get("file_name", "").lower(), reverse=rev)
        elif self.sort_by == "rating":
            out.sort(key=lambda x: int(x.get("rating", 0) or 0), reverse=rev)
        elif self.sort_by == "size":
            out.sort(key=lambda x: int(x.get("size", 0) or 0), reverse=rev)
        elif self.sort_by == "date":
            out.sort(key=lambda x: "".join(self._get_date_parts(x)), reverse=rev)
        return out

    # ── Refresh UI ───────────────────────────────────────────────────────────
    def _refresh_all_ui(self) -> None:
        self._refresh_top_bar()
        self._refresh_query_bar()
        self._refresh_left_panel()
        self._refresh_grid()
        self._refresh_right_panel()

    def _refresh_top_bar(self) -> None:
        all_on = self.filter_mode == "types" and len(self.active_types) == 4
        self.btn_type_all.setStyleSheet(self._pill_qss(all_on))
        for k, b in self.type_btns.items():
            b.setStyleSheet(self._pill_qss(self.filter_mode == "types" and k in self.active_types))
        self.btn_exts.setStyleSheet(self._pill_qss(self.filter_mode == "exts"))
        if self.db:
            pc = self.db.get_pc_info()
            self.btn_pc_alias.setText(f"💻 {pc['pc_alias']}")

    def _pill_qss(self, active: bool) -> str:
        return PILL_ACTIVE_QSS if active else PILL_DEFAULT_QSS

    def _clear_layout(self, lay) -> None:
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif it.layout():
                self._clear_layout(it.layout())

    def _refresh_query_bar(self) -> None:
        self._clear_layout(self.chips_flow)
        self.btn_logic.setText(f"Логика: {'И' if self.tag_logic == 'AND' else 'ИЛИ'}")
        self.btn_clear_search.setVisible(bool(self.search_text))

        for tid in self.selected_tags:
            t = self.tags_map.get(tid)
            if not t:
                continue
            c = TagChipWidget(tid, t["name"], t.get("icon", ""), t.get("style", ""), prefix="")
            c.left_clicked.connect(lambda _t, x=tid: self._remove_query_tag(x))
            c.right_clicked.connect(self._toggle_negate_tag)
            self.chips_flow.addWidget(c)

        for tid in self.negated_tags:
            t = self.tags_map.get(tid)
            if not t:
                continue
            c = TagChipWidget(tid, t["name"], "", "", prefix="НЕ ", negated=True)
            c.left_clicked.connect(lambda _t, x=tid: self._remove_query_tag(x))
            c.right_clicked.connect(self._toggle_negate_tag)
            self.chips_flow.addWidget(c)

        for h in self.selected_hashtags:
            b = self._mk_pill(f"{h} ×", lambda _=False, ht=h: self._remove_query_hashtag(ht))
            b.setStyleSheet("background: transparent; color: #93c5fd; border: 1px solid #60a5fa; border-radius: 10px; padding: 2px 8px; font-size: 11px;")
            self.chips_flow.addWidget(b)

        for h in self.negated_hashtags:
            b = self._mk_pill(f"НЕ {h} ×", lambda _=False, ht=h: self._remove_query_hashtag(ht))
            b.setStyleSheet("background: rgba(185,28,28,70); color: #fecaca; border: 1.5px solid #ef4444; border-radius: 10px; padding: 2px 8px; font-size: 11px;")
            self.chips_flow.addWidget(b)

        if self.no_rating_only:
            self.chips_flow.addWidget(self._mk_pill("Без ★ ×", self._reset_rating_filter))
        elif self.rating_star > 0:
            self.chips_flow.addWidget(self._mk_pill(f"{self.rating_op} {self.rating_star}★ ×", self._reset_rating_filter))

        if self.date_from or self.date_to or self.year_filter != "all":
            pref = {"added": "📥 В БД:", "file": "🕒 Файл:", "event": "📅"}.get(self.date_field, "📅")
            lbl = f"{self.date_from or '...'}..{self.date_to or '...'}" if (self.date_from or self.date_to) else f"{self.year_filter}"
            self.chips_flow.addWidget(self._mk_pill(f"{pref} {lbl} ×", self._reset_date_filter))

        attr_labels = {"tags": "Теги", "date": "Дата", "desc": "Заметка"}
        for ak, albl in attr_labels.items():
            mode = self.attr_filters.get(ak, "all")
            if mode == "has":
                b = self._mk_pill(f"{albl}: Есть ×", lambda _=False, _k=ak: self._set_attr_filter(_k, "all"))
                b.setStyleSheet("background: rgba(34, 197, 94, 40); color: #bbf7d0; border: 1px solid rgba(74, 222, 128, 140); border-radius: 10px; padding: 2px 8px; font-size: 11px;")
                self.chips_flow.addWidget(b)
            elif mode == "none":
                b = self._mk_pill(f"{albl}: Нет ×", lambda _=False, _k=ak: self._set_attr_filter(_k, "all"))
                b.setStyleSheet("background: rgba(239, 68, 68, 40); color: #fecaca; border: 1px solid rgba(248, 113, 113, 140); border-radius: 10px; padding: 2px 8px; font-size: 11px;")
                self.chips_flow.addWidget(b)

    def _refresh_left_panel(self) -> None:
        self.btn_remove_db.setEnabled(self.db is not None)
        self.cb_db.blockSignals(True)
        self.cb_db.clear()
        if not self.known_dbs:
            self.cb_db.addItem("— База не выбрана —", "")
        else:
            for p in self.known_dbs:
                name = os.path.basename(p)
                self.cb_db.addItem(f"🗄 {name}", p)
            if self.db:
                idx = self.cb_db.findData(self.db.db_path)
                if idx >= 0:
                    self.cb_db.setCurrentIndex(idx)
        self.cb_db.blockSignals(False)
        self._refresh_attr_buttons()

        if not self.db:
            self.lbl_db_note.setText("База не выбрана")
            self.lbl_db_note.setStyleSheet(
                "color: #6b7280; font-size: 11px; background: #1e1e21; border: 1px solid #323238; border-radius: 5px; padding: 5px 7px;"
            )
            self._clear_layout(self.roots_lay)
            lbl_e = QLabel("Сначала откройте или создайте базу")
            lbl_e.setStyleSheet("color: #666; font-size: 11px; border: none;")
            self.roots_lay.addWidget(lbl_e)
            self._clear_layout(self.statuses_lay)
            self._clear_layout(self.left_tags_flow)
            self._clear_layout(self.saved_filters_flow)
            return

        db_desc = (self.db.get_meta().get("description") or "").strip()
        if db_desc:
            self.lbl_db_note.setText(db_desc)
            self.lbl_db_note.setStyleSheet(
                "color: #d1d5db; font-size: 11px; background: #1e1e21; border: 1px solid #323238; border-radius: 5px; padding: 5px 7px;"
            )
        else:
            self.lbl_db_note.setText("Вы можете оставить заметку для данной базы знаний в режиме редактирования (БД)")
            self.lbl_db_note.setStyleSheet(
                "color: #6b7280; font-style: italic; font-size: 11px; background: #1e1e21; border: 1px solid #323238; border-radius: 5px; padding: 5px 7px;"
            )

        # Папки поиска
        self._clear_layout(self.roots_lay)
        pc = self.db.get_pc_info()
        for r in pc["roots"]:
            row = QHBoxLayout()
            lbl = QLabel(middle_elide(r, 28))
            lbl.setToolTip(r)
            lbl.setStyleSheet("color: #ddd; font-size: 11.5px; border: none;")
            b_del = QPushButton("×")
            b_del.setFixedSize(18, 18)
            b_del.setStyleSheet("background: transparent; color: #9ca3af; border: none;")
            b_del.clicked.connect(lambda _=False, rp=r: self._remove_scope_folder(rp))
            row.addWidget(lbl, 1)
            row.addWidget(b_del)
            self.roots_lay.addLayout(row)
        if not pc["roots"]:
            lbl_e = QLabel("Папки поиска не заданы")
            lbl_e.setStyleSheet("color: #666; font-size: 11px; border: none;")
            self.roots_lay.addWidget(lbl_e)

        # Статусы (БД и ПК)
        self._clear_layout(self.statuses_lay)
        cnts = {"found": 0, "new": 0, "not_found": 0}
        status_pool = self.intake_items if self.intake_items is not None else self.files_cache
        for f in status_pool:
            cnts[self._get_file_status(f)] += 1
        status_defs = [
            ("found", "#22c55e", "В БД + на ПК"),
            ("new", "#9ca3af", "Новый (не в БД)"),
            ("not_found", "#f97316", "Только в БД (потерян)"),
        ]
        for k, dot_col, title in status_defs:
            on = k in self.visible_statuses
            srow = DesignStatusRow(dot_col, title, cnts[k], visible_on=on)
            srow.eye_clicked.connect(lambda sk=k: self._toggle_status_eye(sk))
            srow.solo_clicked.connect(lambda sk=k: self._solo_status(sk))
            self.statuses_lay.addWidget(srow)
        self.btn_toggle_statuses.setText("Скрыть все" if len(self.visible_statuses) == 3 else "Показать все")

        # Звёзды
        self.filter_stars.set_rating(0 if self.no_rating_only else self.rating_star)
        self.btn_no_rating.setStyleSheet(self._pill_qss(self.no_rating_only))

        # Фильтр по тегам (левая панель)
        self._clear_layout(self.left_tags_flow)
        f_pool = self._get_filtered_files(skip_tags=False)
        f_counts = {t["uuid"]: sum(1 for f in f_pool if t["uuid"] in f.get("tags", [])) for t in self.tags_cache}
        if not self.tags_cache:
            lbl_nt = QLabel("Тегов пока нет")
            lbl_nt.setStyleSheet("color: #666; font-size: 11px; border: none;")
            self.left_tags_flow.addWidget(lbl_nt)
        for t in self.tags_cache:
            tid = t["uuid"]
            sel = tid in self.selected_tags
            neg = tid in self.negated_tags
            cnt = f_counts.get(tid, 0)
            ch = TagChipWidget(
                tid, t["name"], t.get("icon", ""), t.get("style", ""),
                count=cnt, prefix=("НЕ " if neg else ""), selected=sel, negated=neg,
                dimmed=(cnt == 0 and not sel and not neg),
            )
            ch.left_clicked.connect(self._on_filter_tag_left)
            ch.right_clicked.connect(self._toggle_negate_tag)
            self.left_tags_flow.addWidget(ch)

        # Каскад дат
        years = sorted({self._get_date_parts(f)[0] for f in self.files_cache if self._get_date_parts(f)[0]}, reverse=True)
        self.cb_year.blockSignals(True)
        self.cb_year.clear()
        self.cb_year.addItem("Год", "all")
        for y in years:
            self.cb_year.addItem(y, y)
        yi = self.cb_year.findData(self.year_filter)
        self.cb_year.setCurrentIndex(yi if yi >= 0 else 0)
        self.cb_year.blockSignals(False)

        months_base = [f for f in self.files_cache if self.year_filter == "all" or self._get_date_parts(f)[0] == self.year_filter]
        months = sorted({self._get_date_parts(f)[1] for f in months_base if self._get_date_parts(f)[1]})
        self.cb_month.blockSignals(True)
        self.cb_month.clear()
        self.cb_month.addItem("Мес.", "all")
        for m in months:
            self.cb_month.addItem(MONTH_NAMES.get(m, m), m)
        mi = self.cb_month.findData(self.month_filter)
        self.cb_month.setCurrentIndex(mi if mi >= 0 else 0)
        self.cb_month.blockSignals(False)

        days_base = [f for f in months_base if self.month_filter == "all" or self._get_date_parts(f)[1] == self.month_filter]
        days = sorted({self._get_date_parts(f)[2] for f in days_base if self._get_date_parts(f)[2]})
        self.cb_day.blockSignals(True)
        self.cb_day.clear()
        self.cb_day.addItem("День", "all")
        for d in days:
            self.cb_day.addItem(d, d)
        di = self.cb_day.findData(self.day_filter)
        self.cb_day.setCurrentIndex(di if di >= 0 else 0)
        self.cb_day.blockSignals(False)

        # Сохранённые фильтры
        self._clear_layout(self.saved_filters_flow)
        sfs = self.db.get_saved_filters()
        if not sfs:
            lbl_ns = QLabel("Нет сохранённых фильтров")
            lbl_ns.setStyleSheet("color: #666; font-size: 11px; border: none;")
            self.saved_filters_flow.addWidget(lbl_ns)
        for sf in sfs:
            row_w = QFrame()
            row_w.setStyleSheet("QFrame { background: #2b3240; border: 1px solid #3b82f6; border-radius: 10px; }")
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(6, 2, 4, 2)
            rl.setSpacing(3)
            b_ap = QPushButton(f"🔖 {sf['name']}")
            b_ap.setStyleSheet("background: transparent; color: #dbeafe; border: none; font-size: 11px;")
            b_ap.clicked.connect(lambda _=False, q=sf["query"]: self._apply_saved_filter(q))
            b_rm = QPushButton("×")
            b_rm.setStyleSheet("background: transparent; color: #93c5fd; border: none; font-size: 11px;")
            b_rm.clicked.connect(lambda _=False, sid=sf["uuid"]: self._delete_saved_filter(sid))
            rl.addWidget(b_ap)
            rl.addWidget(b_rm)
            self.saved_filters_flow.addWidget(row_w)

    def _refresh_grid(self) -> None:
        in_intake = self.intake_items is not None
        self.btn_add_intake.setVisible(not in_intake)
        self.btn_add_intake.setEnabled(self.db is not None)
        self.btn_add_intake.setToolTip("" if self.db is not None else "Сначала выберите или создайте базу знаний (.mkdb)")
        self.btn_exit_intake.setVisible(in_intake)
        if in_intake:
            self.intake_strip.setStyleSheet("QFrame { background: rgba(22,163,74,45); border-bottom: 1px solid #22c55e; }")
            self.lbl_intake.setText(f"📥 Режим разбора: показаны только добавленные файлы ({len(self.intake_items)})")
        elif self.db is None:
            self.intake_strip.setStyleSheet("QFrame { background: #261d1d; border-bottom: 1px solid #7f1d1d; }")
            self.lbl_intake.setText("⚠️ База знаний не выбрана • Откройте или создайте .mkdb, чтобы добавлять файлы на разбор")
        else:
            self.intake_strip.setStyleSheet("QFrame { background: #1c2229; border-bottom: 1px solid #2d3748; }")
            self.lbl_intake.setText("🔍 Режим просмотра и поиска по БД • Перетащите файлы или папку сюда для разметки")

        files = self._get_filtered_files()
        total_bytes = sum(int(f.get("size", 0) or 0) for f in files)
        self.lbl_count.setText(f"Найдено: {len(files)} ({format_size_short(total_bytes)})")
        self.btn_clear_sel.setVisible(len(self.multi_select) > 0)
        self.btn_quick_prev.setStyleSheet(self._pill_qss(self.quick_preview_on))
        self.btn_view_grid.setStyleSheet(self._pill_qss(self.view_mode == "grid"))
        self.btn_view_table.setStyleSheet(self._pill_qss(self.view_mode == "table"))
        self.btn_view_lightbox.setStyleSheet(self._pill_qss(self.view_mode == "lightbox"))

        self.grid_scroll.setVisible(self.view_mode == "grid")
        self.table_view.setVisible(self.view_mode == "table")
        self.lightbox_view.setVisible(self.view_mode == "lightbox")
        self.pager_bar.setVisible(self.view_mode != "lightbox")

        if self.view_mode == "lightbox":
            self.lightbox_view.set_data(files, self.tags_map, self.active_file_uuid)
            return
        self.lightbox_view.stop_media()

        total_pages = max(1, (len(files) + self.page_size - 1) // self.page_size)
        if self.cur_page > total_pages:
            self.cur_page = total_pages
        if self.cur_page < 1:
            self.cur_page = 1
        start_idx = (self.cur_page - 1) * self.page_size
        page_items = files[start_idx:start_idx + self.page_size]
        self.lbl_pager.setText(f"Страница {self.cur_page} из {total_pages} (показано {len(page_items)} из {len(files)})")
        self.btn_prev_page.setEnabled(self.cur_page > 1)
        self.btn_next_page.setEnabled(self.cur_page < total_pages)

        if self.view_mode == "table":
            self.table_view.setRowCount(len(page_items))
            for r, f in enumerate(page_items):
                fid = self._file_id(f)
                self.table_view.setItem(r, 0, QTableWidgetItem(f.get("file_name", "")))
                st = self._get_file_status(f)
                st_txt = "🟢 В БД + на ПК" if st == "found" else ("🟠 Только в БД" if st == "not_found" else "⚪ Новый")
                self.table_view.setItem(r, 1, QTableWidgetItem(st_txt))
                self.table_view.setItem(r, 2, QTableWidgetItem(format_size_short(int(f.get("size", 0)))))
                ev = "-".join(p for p in [f.get("event_year", ""), f.get("event_month", ""), f.get("event_day", "")] if p)
                self.table_view.setItem(r, 3, QTableWidgetItem(ev or "—"))
                rt = int(f.get("rating", 0) or 0)
                self.table_view.setItem(r, 4, QTableWidgetItem("★" * rt if rt else "—"))
                self.table_view.setItem(r, 5, QTableWidgetItem(" ".join(extract_hashtags(f.get("description", "")))))
                self.table_view.item(r, 0).setData(Qt.ItemDataRole.UserRole, fid)
            return

        self._clear_layout(self.grid_flow)
        if not page_items:
            msg = (
                "База знаний не выбрана. Нажмите «Открыть», «+ Новая» или перетащите файл .mkdb в левую панель."
                if not self.db and not in_intake
                else "По выбранным фильтрам файлов нет."
            )
            lbl = QLabel(msg)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: #888; padding: 20px; border: none;")
            self.grid_flow.addWidget(lbl)
            return

        for f in page_items:
            fid = self._file_id(f)
            card = KBFileCardWidget(
                f, self.tags_map,
                is_active=(fid == self.active_file_uuid),
                is_checked=(fid in self.multi_select),
                in_intake_mode=in_intake,
                tag_priority_map=self.card_tag_priority,
            )
            card.clicked.connect(self._on_card_clicked)
            card.double_clicked.connect(self._open_file_external)
            card.check_toggled.connect(self._toggle_card_check)
            card.context_requested.connect(self._open_card_context_menu)
            card.exclude_requested.connect(self._exclude_file)
            card.overflow_clicked.connect(self._open_tags_popover)
            card.hover_entered.connect(self._on_card_hover)
            card.hover_left.connect(self._on_card_hover_left)
            self.grid_flow.addWidget(card)
        self.grid_flow.invalidate()
        self.grid_flow.activate()

    def _get_target_files(self) -> List[Dict[str, Any]]:
        pool = self.intake_items if self.intake_items is not None else self.files_cache
        if len(self.multi_select) >= 2:
            return [f for f in pool if self._file_id(f) in self.multi_select]
        for f in pool:
            if self._file_id(f) == self.active_file_uuid:
                return [f]
        filtered = self._get_filtered_files()
        return [filtered[0]] if filtered else []

    def _refresh_right_panel(self) -> None:
        targets = self._get_target_files()
        is_multi = len(targets) >= 2
        active = targets[0] if targets else None

        show_single = not is_multi and active is not None
        self.lbl_prev_img.setVisible(show_single)
        self.prev_splitter.setVisible(show_single)
        self.desc_edit.setVisible(show_single)
        self.btn_copy_file.setVisible(show_single)
        self.btn_reveal_file.setVisible(show_single)
        self.btn_skip_file.setVisible(show_single)
        self.btn_del_from_db.setVisible(show_single and bool(active.get("uuid")))

        if is_multi:
            self._video_frame_timer.stop()
            self._pending_video_req = None
            self._active_preview_fid = None
            self._active_preview_pm = None
            self._active_preview_ext = ""
            self.lbl_insp_name.setText(f"Выбрано файлов: {len(targets)}")
            self.lbl_insp_meta.setText("Оценка, дата и теги ниже применяются ко всей группе")
            self.insp_stars.set_rating(0)
        elif active:
            fid = self._file_id(active)
            if fid != self._active_preview_fid:
                self._video_frame_timer.stop()
                self._pending_video_req = None
                self._active_preview_fid = fid
                self._active_preview_ext = active.get("ext", "").upper().lstrip(".") or "FILE"
                self._active_preview_pm = None

                fp = active.get("full_path", "")
                ext_low = os.path.splitext(fp or active.get("file_name", ""))[1].lower()
                if fp and safe_path_exists(fp) and not is_cloud_offline_file(fp):
                    if ext_low in IMAGE_EXTS:
                        self._active_preview_pm = self._load_hq_image_pixmap(fp)
                    elif ext_low in VIDEO_EXTS:
                        self._pending_video_req = (fid, fp)
                        self._video_frame_timer.start(150)

                if self._active_preview_pm is None and active.get("thumbnail_blob"):
                    pm = QPixmap()
                    if pm.loadFromData(active["thumbnail_blob"]):
                        self._active_preview_pm = pm

            self._render_inspector_preview()
            self.lbl_insp_name.setText(active.get("file_name", ""))
            res = f"{active['width']}×{active['height']}" if active.get("width") else "—"
            self.lbl_insp_meta.setText(f"{format_size_short(int(active.get('size', 0)))}  •  {res}  •  ПК: {active.get('last_seen_pc', '')}")
            r = int(active.get("rating", 0) or 0)
            self.insp_stars.set_rating(r)
            if not self.desc_edit.hasFocus():
                self.desc_edit.blockSignals(True)
                self.desc_edit.setPlainText(active.get("description", ""))
                self.desc_edit.blockSignals(False)
        else:
            self._video_frame_timer.stop()
            self._pending_video_req = None
            self._active_preview_fid = None
            self._active_preview_pm = None
            self._active_preview_ext = ""
            self.lbl_insp_name.setText("Выберите файл")
            self.lbl_insp_meta.setText("")

        # Каскадная дата события справа
        self._populate_event_date_combos(active if not is_multi else None)

        # Назначенные теги
        self._clear_layout(self.assigned_flow)
        assigned_ids: Set[str] = set()
        for f in targets:
            assigned_ids.update(f.get("tags", []))
        if not assigned_ids:
            l_no = QLabel("Нет тегов")
            l_no.setStyleSheet("color: #666; font-size: 11px; border: none;")
            self.assigned_flow.addWidget(l_no)
        for tid in assigned_ids:
            t = self.tags_map.get(tid)
            if t:
                ch = TagChipWidget(tid, t["name"], t.get("icon", ""), t.get("style", ""))
                ch.left_clicked.connect(self._remove_tag_from_targets)
                self.assigned_flow.addWidget(ch)

        # Рекомендуемые (исключая свёрнутые группы и подгруппы)
        show_rec = bool(targets)
        self.lbl_rec_title.setVisible(show_rec)
        self.rec_wrap.setVisible(show_rec)
        self._clear_layout(self.rec_flow)
        if show_rec:
            open_g = {g["uuid"] for g in self.groups_cache if not g.get("collapsed")}
            closed_sg = {sg["uuid"] for sg in self.subgroups_cache if sg.get("collapsed")}
            rec_tags = [
                t for t in self.tags_cache
                if t["uuid"] not in assigned_ids and t["group_uuid"] in open_g and t.get("subgroup_uuid") not in closed_sg
            ][:6]
            for t in rec_tags:
                ch = TagChipWidget(t["uuid"], t["name"], t.get("icon", ""), t.get("style", ""), prefix="+ ")
                ch.left_clicked.connect(self._add_tag_to_targets)
                self.rec_flow.addWidget(ch)

        # Дерево групп и тегов (только Назначение; Редактировать/Удалить через ПКМ)
        self._clear_layout(self.groups_lay)
        any_exp = any(not g.get("collapsed") for g in self.groups_cache)
        self.btn_collapse_all_groups.setText("⊟ Свернуть все" if any_exp else "⊞ Развернуть все")

        q_tag = self.inp_quick_tag.text().strip().lower()
        tag_counts = {t["uuid"]: sum(1 for f in self.files_cache if t["uuid"] in f.get("tags", [])) for t in self.tags_cache}

        for g_idx, g in enumerate(self.groups_cache):
            g_tags = [t for t in self.tags_cache if t["group_uuid"] == g["uuid"] and (not q_tag or q_tag in t["name"].lower())]
            if q_tag and not g_tags:
                continue
            g_card = QFrame()
            g_card.setObjectName("groupCard")
            g_card.setStyleSheet("QFrame#groupCard { background: #27272b; border: 1px solid #38383d; border-radius: 6px; }")
            gl = QVBoxLayout(g_card)
            gl.setContentsMargins(1, 1, 1, 6)
            gl.setSpacing(4)

            ic = f"{g['icon']} " if g.get("icon") else ""
            g_btns: List[QPushButton] = [
                self._mk_mini_pill("+ Подгр.", lambda _=False, gid=g["uuid"]: self._open_entity_builder("subgroup", gid)),
                self._mk_mini_pill("+ Тег", lambda _=False, gid=g["uuid"]: self._open_entity_builder("tag", gid)),
            ]
            g_hdr = DesignGroupHeader(
                f" {ic}{g['name']}",
                accent_color=g.get("color", "#3b82f6"),
                collapsed=bool(g.get("collapsed")) and not q_tag,
                extra_buttons=g_btns,
            )
            g_hdr.toggled.connect(lambda gid=g["uuid"], col=bool(g.get("collapsed")): self._toggle_group(gid, not col))
            g_hdr.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            g_hdr.customContextMenuRequested.connect(
                lambda pos, grp=g, idx=g_idx, w=g_hdr: self._open_group_context_menu(grp, idx, w.mapToGlobal(pos))
            )
            gl.addWidget(g_hdr)

            if not g.get("collapsed") or q_tag:
                top_w = QWidget()
                top_f = FlowLayout(top_w, margin=6, spacing=4)
                for t in g_tags:
                    if not t.get("subgroup_uuid"):
                        top_f.addWidget(self._make_tree_chip(t, tag_counts.get(t["uuid"], 0), t["uuid"] in assigned_ids))
                gl.addWidget(top_w)

                for sg in self.subgroups_cache:
                    if sg["group_uuid"] != g["uuid"]:
                        continue
                    sg_tags = [t for t in g_tags if t.get("subgroup_uuid") == sg["uuid"]]
                    if q_tag and not sg_tags:
                        continue
                    sg_wrap = QWidget()
                    swl = QVBoxLayout(sg_wrap)
                    swl.setContentsMargins(6, 0, 6, 0)
                    sg_box = DesignSubgroupBox(line_color=sg.get("color", "#60a5fa"))
                    sg_box.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    sg_box.customContextMenuRequested.connect(
                        lambda pos, sgrp=sg, w=sg_box: self._open_subgroup_context_menu(sgrp, w.mapToGlobal(pos))
                    )
                    sgl = QVBoxLayout(sg_box)
                    sgl.setContentsMargins(8, 4, 4, 4)
                    sgl.setSpacing(3)
                    sgh = QHBoxLayout()
                    sg_ic = f"{sg['icon']} " if sg.get("icon") else ""
                    b_sg = QPushButton(f" {sg_ic}{sg['name']}")
                    b_sg.setIcon(QIcon(self._icon_path("move-right.svg" if sg.get("collapsed") and not q_tag else "chevron-down.svg")))
                    b_sg.setIconSize(QSize(10, 10))
                    b_sg.setCursor(Qt.CursorShape.PointingHandCursor)
                    b_sg.setStyleSheet(f"text-align: left; background: transparent; border: none; color: {sg.get('color', '#bbb')}; font-size: 11px; font-weight: 600; padding: 1px 0;")
                    b_sg.clicked.connect(lambda _=False, sid=sg["uuid"], col=bool(sg.get("collapsed")): self._toggle_subgroup(sid, not col))
                    sgh.addWidget(b_sg, 1)
                    sgh.addWidget(self._mk_mini_pill("+ Тег", lambda _=False, gid=g["uuid"], sid=sg["uuid"]: self._open_entity_builder("tag", gid, sid)))
                    sgl.addLayout(sgh)
                    if not sg.get("collapsed") or q_tag:
                        sg_w = QWidget()
                        sg_f = FlowLayout(sg_w, margin=2, spacing=4)
                        for t in sg_tags:
                            sg_f.addWidget(self._make_tree_chip(t, tag_counts.get(t["uuid"], 0), t["uuid"] in assigned_ids))
                        sgl.addWidget(sg_w)
                    swl.addWidget(sg_box)
                    gl.addWidget(sg_wrap)
            self.groups_lay.addWidget(g_card)

    def _make_tree_chip(self, t: Dict[str, Any], cnt: int, is_assigned: bool = False) -> TagChipWidget:
        tid = t["uuid"]
        ch = TagChipWidget(tid, t["name"], t.get("icon", ""), t.get("style", ""), count=cnt, prefix=("✓ " if is_assigned else "+ "), selected=is_assigned)
        ch.left_clicked.connect(self._on_tree_tag_left)
        ch.right_clicked.connect(lambda _tid=tid, w=ch: self._open_tag_context_menu(_tid, QCursor.pos()))
        return ch

    def _populate_event_date_combos(self, active: Optional[Dict[str, Any]]) -> None:
        ey = str(active.get("event_year", "") or "") if active else ""
        em = str(active.get("event_month", "") or "") if active else ""
        ed = str(active.get("event_day", "") or "") if active else ""

        self.cb_ev_year.blockSignals(True)
        self.cb_ev_year.clear()
        self.cb_ev_year.addItem("Год", "")
        years_list = [str(yr) for yr in range(datetime.now().year, 1849, -1)]
        if ey and ey not in years_list:
            years_list.insert(0, ey)
        for y in years_list:
            self.cb_ev_year.addItem(y, y)
        yi = self.cb_ev_year.findData(ey)
        self.cb_ev_year.setCurrentIndex(yi if yi >= 0 else 0)
        self.cb_ev_year.blockSignals(False)

        self.cb_ev_month.blockSignals(True)
        self.cb_ev_month.clear()
        self.cb_ev_month.addItem("Месяц", "")
        for k, v in MONTH_NAMES.items():
            self.cb_ev_month.addItem(v, k)
        mi = self.cb_ev_month.findData(em)
        self.cb_ev_month.setCurrentIndex(mi if mi >= 0 else 0)
        self.cb_ev_month.setEnabled(bool(ey) or active is None)
        self.cb_ev_month.blockSignals(False)

        self.cb_ev_day.blockSignals(True)
        self.cb_ev_day.clear()
        self.cb_ev_day.addItem("День", "")
        for d in range(1, 32):
            ds = f"{d:02d}"
            self.cb_ev_day.addItem(ds, ds)
        di = self.cb_ev_day.findData(ed)
        self.cb_ev_day.setCurrentIndex(di if di >= 0 else 0)
        self.cb_ev_day.setEnabled((bool(ey) and bool(em)) or active is None)
        self.cb_ev_day.blockSignals(False)

    # ── Actions ──────────────────────────────────────────────────────────────
    def _ensure_saved_in_db(self, f: Dict[str, Any]) -> str:
        if f.get("uuid"):
            return f["uuid"]
        old_id = self._file_id(f)
        fuid = self.db.upsert_file(f)
        f["uuid"] = fuid
        if self.active_file_uuid == old_id:
            self.active_file_uuid = fuid
        if old_id in self.multi_select:
            self.multi_select.discard(old_id)
            self.multi_select.add(fuid)
        self.files_cache = self.db.get_all_files()
        return fuid

    def _add_tag_to_targets(self, tid: str) -> None:
        targets = self._get_target_files()
        if not targets or not self.db:
            return
        uuids = [self._ensure_saved_in_db(f) for f in targets]
        self.db.assign_tag(uuids, tid)
        for f in targets:
            if tid not in f.get("tags", []):
                f.setdefault("tags", []).append(tid)
        self.db.log_action("assign_tag", f"Назначен тег {self.tags_map.get(tid, {}).get('name', '')} ({len(uuids)})")
        self._reload_from_db()

    def _remove_tag_from_targets(self, tid: str) -> None:
        targets = self._get_target_files()
        if not targets or not self.db:
            return
        uuids = [f["uuid"] for f in targets if f.get("uuid")]
        if uuids:
            self.db.unassign_tag(uuids, tid)
        for f in targets:
            if tid in f.get("tags", []):
                f["tags"].remove(tid)
        self._reload_from_db()

    def _set_target_rating(self, rating: int) -> None:
        targets = self._get_target_files()
        if not targets or not self.db:
            return
        for f in targets:
            if not f.get("uuid") and rating == 0:
                continue
            fuid = self._ensure_saved_in_db(f)
            self.db.update_file_fields(fuid, rating=rating)
            f["rating"] = rating
        self._reload_from_db()

    def _on_ev_year_changed(self) -> None:
        y = self.cb_ev_year.currentData() or ""
        for f in self._get_target_files():
            if not f.get("uuid") and not y:
                continue
            fuid = self._ensure_saved_in_db(f)
            f["event_year"] = y
            if not y:
                f["event_month"] = ""
                f["event_day"] = ""
            self.db.update_file_fields(fuid, event_year=f["event_year"], event_month=f["event_month"], event_day=f["event_day"])
        self._reload_from_db()

    def _on_ev_month_changed(self) -> None:
        m = self.cb_ev_month.currentData() or ""
        for f in self._get_target_files():
            if not f.get("uuid"):
                continue
            f["event_month"] = m
            if not m:
                f["event_day"] = ""
            self.db.update_file_fields(f["uuid"], event_month=f["event_month"], event_day=f["event_day"])
        self._reload_from_db()

    def _on_ev_day_changed(self) -> None:
        d = self.cb_ev_day.currentData() or ""
        for f in self._get_target_files():
            if not f.get("uuid"):
                continue
            f["event_day"] = d
            self.db.update_file_fields(f["uuid"], event_day=d)
        self._reload_from_db()

    def _clear_target_date(self) -> None:
        for f in self._get_target_files():
            if f.get("uuid"):
                self.db.update_file_fields(f["uuid"], event_year="", event_month="", event_day="")
            f["event_year"] = f["event_month"] = f["event_day"] = ""
        self._reload_from_db()

    def _copy_date_from_file_btn(self) -> None:
        for f in self._get_target_files():
            raw = (f.get("media_taken_at") or f.get("file_modified_at") or "")[:10]
            parts = raw.split("-")
            if parts and parts[0]:
                fuid = self._ensure_saved_in_db(f)
                f["event_year"] = parts[0]
                f["event_month"] = parts[1] if len(parts) > 1 else ""
                f["event_day"] = parts[2] if len(parts) > 2 else ""
                self.db.update_file_fields(fuid, event_year=f["event_year"], event_month=f["event_month"], event_day=f["event_day"])
        self._reload_from_db()

    def _save_active_description(self, txt: str) -> None:
        targets = self._get_target_files()
        if len(targets) != 1 or not self.db:
            return
        f = targets[0]
        if txt == f.get("description", ""):
            return
        if not f.get("uuid") and not txt:
            return
        fuid = self._ensure_saved_in_db(f)
        f["description"] = txt
        self.db.update_file_fields(fuid, description=txt)
        self._refresh_grid()

    def _on_filter_tag_left(self, tid: str) -> None:
        self.negated_tags.discard(tid)
        if tid in self.selected_tags:
            self.selected_tags.remove(tid)
        else:
            self.selected_tags.add(tid)
        self.cur_page = 1
        self._refresh_all_ui()

    def _on_tree_tag_left(self, tid: str) -> None:
        self._toggle_tag_on_targets(tid)

    def _toggle_tag_on_targets(self, tid: str) -> None:
        targets = self._get_target_files()
        if not targets:
            return
        if all(tid in f.get("tags", []) for f in targets):
            self._remove_tag_from_targets(tid)
        else:
            self._add_tag_to_targets(tid)

    def _on_quick_tag_enter(self) -> None:
        q = self.inp_quick_tag.text().strip().lower()
        if not q:
            return
        matched = next((t for t in self.tags_cache if q in t["name"].lower()), None)
        if matched:
            self._add_tag_to_targets(matched["uuid"])
            self.inp_quick_tag.clear()

    def _open_tag_context_menu(self, tid: str, global_pos: QPoint) -> None:
        t = self.tags_map.get(tid)
        if not t:
            return
        menu = QMenu(self)
        menu.setStyleSheet("QMenu { background: #26262a; color: #eee; border: 1px solid #4b4b52; } QMenu::item:selected { background: #2563eb; }")
        act_edit = menu.addAction("✏️ Редактировать тег")
        act_del = menu.addAction("🗑 Удалить тег из базы")
        chosen = menu.exec(global_pos)
        if chosen == act_edit:
            self._open_entity_edit("tag", t)
        elif chosen == act_del:
            self._delete_tag_confirm(t)

    def _open_group_context_menu(self, grp: Dict[str, Any], g_idx: int, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet("QMenu { background: #26262a; color: #eee; border: 1px solid #4b4b52; } QMenu::item:selected { background: #2563eb; }")
        act_up = menu.addAction("↑ Поднять группу выше") if g_idx > 0 else None
        act_dn = menu.addAction("↓ Опустить группу ниже") if g_idx < len(self.groups_cache) - 1 else None
        act_edit = menu.addAction("✏️ Редактировать группу")
        act_del = menu.addAction("🗑 Удалить группу")
        chosen = menu.exec(global_pos)
        if act_up and chosen == act_up:
            self._move_group(grp["uuid"], -1)
        elif act_dn and chosen == act_dn:
            self._move_group(grp["uuid"], 1)
        elif chosen == act_edit:
            self._open_entity_edit("group", grp)
        elif chosen == act_del:
            self._delete_group_confirm(grp)

    def _open_subgroup_context_menu(self, sgrp: Dict[str, Any], global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet("QMenu { background: #26262a; color: #eee; border: 1px solid #4b4b52; } QMenu::item:selected { background: #2563eb; }")
        act_edit = menu.addAction("✏️ Редактировать подгруппу")
        act_del = menu.addAction("🗑 Удалить подгруппу")
        chosen = menu.exec(global_pos)
        if chosen == act_edit:
            self._open_entity_edit("subgroup", sgrp)
        elif chosen == act_del:
            self._delete_subgroup_confirm(sgrp)

    def _toggle_negate_tag(self, tid: str) -> None:
        if tid in self.negated_tags:
            self.negated_tags.remove(tid)
        else:
            self.selected_tags.discard(tid)
            self.negated_tags.add(tid)
        self.cur_page = 1
        self._refresh_all_ui()

    def _remove_query_tag(self, tid: str) -> None:
        self.selected_tags.discard(tid)
        self.negated_tags.discard(tid)
        self._refresh_all_ui()

    def _toggle_search_hashtag(self, h: str) -> None:
        if h in self.selected_hashtags:
            self.selected_hashtags.remove(h)
        else:
            self.negated_hashtags.discard(h)
            self.selected_hashtags.add(h)
        self._refresh_all_ui()

    def _remove_query_hashtag(self, h: str) -> None:
        self.selected_hashtags.discard(h)
        self.negated_hashtags.discard(h)
        self._refresh_all_ui()

    def _on_popover_tag_clicked(self, tid: str) -> None:
        self._on_filter_tag_left(tid)
        if self.active_file_uuid:
            pool = self._get_filtered_files()
            rec = next((f for f in pool if self._file_id(f) == self.active_file_uuid), None)
            if rec:
                t_objs = [self.tags_map[x] for x in rec.get("tags", []) if x in self.tags_map]
                self.tags_popover.populate(t_objs, extract_hashtags(rec.get("description", "")), self.selected_tags, self.selected_hashtags)

    def _open_tags_popover(self, fid: str, global_pos: QPoint) -> None:
        pool = self._get_filtered_files()
        rec = next((f for f in pool if self._file_id(f) == fid), None)
        if not rec:
            return
        self.active_file_uuid = fid
        t_objs = [self.tags_map[x] for x in rec.get("tags", []) if x in self.tags_map]
        self.tags_popover.populate(t_objs, extract_hashtags(rec.get("description", "")), self.selected_tags, self.selected_hashtags)
        self.tags_popover.move(global_pos)
        self.tags_popover.show()

    # ── Builders / Delete / Modals ───────────────────────────────────────────
    def _open_entity_builder(self, kind: str, group_uuid: Optional[str], subgroup_uuid: Optional[str] = None) -> None:
        if not self.db:
            return
        dlg = EntityBuilderDialog(kind, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            name = dlg.inp_name.text().strip()
            if kind == "group":
                self.db.create_group(name, dlg.selected_icon, dlg.color1)
            elif kind == "subgroup" and group_uuid:
                self.db.create_subgroup(group_uuid, name, dlg.selected_icon, dlg.color1)
            elif kind == "tag" and group_uuid:
                self.db.create_tag(group_uuid, name, dlg.selected_icon, dlg.build_style(), subgroup_uuid)
            self._reload_from_db()

    def _open_entity_edit(self, kind: str, obj: Dict[str, Any]) -> None:
        if not self.db:
            return
        st = obj.get("style", "") if kind == "tag" else obj.get("color", "#3b82f6")
        dlg = EntityBuilderDialog(kind, name=obj["name"], icon=obj.get("icon", ""), style_or_color=st, is_edit=True, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            name = dlg.inp_name.text().strip()
            if kind == "tag":
                self.db.update_tag(obj["uuid"], name, dlg.selected_icon, dlg.build_style())
            elif kind == "group":
                self.db.update_group(obj["uuid"], name, dlg.selected_icon, dlg.color1)
            else:
                self.db.update_subgroup(obj["uuid"], name, dlg.selected_icon, dlg.color1)
            self._reload_from_db()

    def _delete_tag_confirm(self, t: Dict[str, Any]) -> None:
        prev = TagChipWidget(t["uuid"], t["name"], t.get("icon", ""), t.get("style", ""))
        used = sum(1 for f in self.files_cache if t["uuid"] in f.get("tags", []))
        dlg = DarkConfirmDialog(
            "Удалить тег",
            f"Удалить тег из базы знаний? Назначен файлам: {used}.\n(Сами файлы останутся в БД со статусом «Без тегов»).",
            ok_text="Удалить тег", danger=True, preview_widget=prev, parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.delete_tag(t["uuid"])
            self.selected_tags.discard(t["uuid"])
            self.negated_tags.discard(t["uuid"])
            self._reload_from_db()

    def _delete_subgroup_confirm(self, sg: Dict[str, Any]) -> None:
        w = QWidget()
        fl = FlowLayout(w, margin=2, spacing=4)
        for t in self.tags_cache:
            if t.get("subgroup_uuid") == sg["uuid"]:
                fl.addWidget(TagChipWidget(t["uuid"], t["name"], t.get("icon", ""), t.get("style", "")))
        dlg = DarkConfirmDialog(
            "Удалить подгруппу",
            f"Удалить подгруппу «{sg['name']}» и все входящие теги?",
            ok_text="Удалить подгруппу", danger=True, preview_widget=w, parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.delete_subgroup(sg["uuid"])
            self._reload_from_db()

    def _delete_group_confirm(self, g: Dict[str, Any]) -> None:
        w = QWidget()
        fl = FlowLayout(w, margin=2, spacing=4)
        for t in self.tags_cache:
            if t.get("group_uuid") == g["uuid"]:
                fl.addWidget(TagChipWidget(t["uuid"], t["name"], t.get("icon", ""), t.get("style", "")))
        dlg = DarkConfirmDialog(
            "Удалить группу тегов",
            f"Удалить группу «{g['name']}» со всеми подгруппами и тегами?",
            ok_text="Удалить группу", danger=True, preview_widget=w, parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.delete_group(g["uuid"])
            self._reload_from_db()

    # ── Misc handlers ────────────────────────────────────────────────────────
    def _toggle_group(self, gid: str, collapsed: bool) -> None:
        if not self.db:
            return
        self.db.set_group_collapsed(gid, collapsed)
        self._reload_from_db()

    def _move_group(self, gid: str, delta: int) -> None:
        if not self.db:
            return
        ids = [g["uuid"] for g in self.groups_cache]
        if gid not in ids:
            return
        i = ids.index(gid)
        j = i + delta
        if 0 <= j < len(ids):
            ids[i], ids[j] = ids[j], ids[i]
            self.db.reorder_groups(ids)
            self._reload_from_db()
            self.card_tag_priority = {g["uuid"]: idx for idx, g in enumerate(self.groups_cache)}
            self._refresh_grid()

    def _apply_group_priority_to_cards(self) -> None:
        self.card_tag_priority = {g["uuid"]: idx for idx, g in enumerate(self.groups_cache)}
        self._refresh_grid()

    def _toggle_subgroup(self, sgid: str, collapsed: bool) -> None:
        self.db.set_subgroup_collapsed(sgid, collapsed)
        self._reload_from_db()

    def _toggle_all_groups(self) -> None:
        if not self.db:
            return
        collapse = any(not g.get("collapsed") for g in self.groups_cache)
        for g in self.groups_cache:
            self.db.set_group_collapsed(g["uuid"], collapse)
        self._reload_from_db()

    def _set_tag_mode(self, mode: str) -> None:
        self.tag_mode = mode
        self._refresh_right_panel()

    def _set_assign_submode(self, sub: str) -> None:
        self.assign_submode = sub
        self._refresh_right_panel()

    def _on_db_combo_changed(self) -> None:
        p = self.cb_db.currentData()
        if p and self.db and os.path.abspath(p) != os.path.abspath(self.db.db_path):
            self._open_db(p)

    def _open_existing_db(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Открыть базу знаний", "", "Media Keeper DB (*.mkdb)")
        if p:
            self._open_db(p)

    def _create_new_db(self) -> None:
        start_dir = (
            os.path.dirname(self.db.db_path)
            if self.db
            else os.path.dirname(self._default_db_path())
        )
        if not os.path.isdir(start_dir):
            start_dir = os.path.expanduser("~")
        new_path, _ = QFileDialog.getSaveFileName(
            self,
            "Создать новую базу знаний",
            os.path.join(start_dir, "KnowledgeBase.mkdb"),
            "Media Keeper DB (*.mkdb)",
        )
        if not new_path:
            return
        if not new_path.lower().endswith(".mkdb"):
            new_path += ".mkdb"
        self._open_db(new_path)

    def _open_db_editor(self) -> None:
        if self.db:
            DatabaseEditorDialog(self.db, self).exec()
            self._reload_from_db()

    def _add_scope_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку для поиска файлов из БД")
        if folder and self.db:
            self.db.add_pc_root(folder)
            self._refresh_left_panel()

    def _remove_scope_folder(self, path: str) -> None:
        if self.db:
            self.db.remove_pc_root(path)
            self._refresh_left_panel()

    def _scan_db_locations(self) -> None:
        if not self.db:
            return
        pc = self.db.get_pc_info()
        w = KBRelinkScanWorker(self.files_cache, pc["roots"], self)
        w.finished_scan.connect(lambda found, miss, _cand: self._apply_scan_statuses(found, miss))
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _apply_scan_statuses(self, found: List[str], missing: List[str]) -> None:
        for uid in found:
            self.db.update_file_fields(uid, status="active")
        for uid in missing:
            self.db.update_file_fields(uid, status="missing")
        self._reload_from_db()

    def _scan_and_relink(self) -> None:
        if not self.db:
            return
        pc = self.db.get_pc_info()
        w = KBRelinkScanWorker(self.files_cache, pc["roots"], self)
        w.finished_scan.connect(self._on_relink_scan_done)
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _on_relink_scan_done(self, found: List[str], missing: List[str], candidates: List[Dict[str, Any]]) -> None:
        self._apply_scan_statuses(found, missing)
        RelinkMissingDialog(self.db, candidates, self).exec()
        self._reload_from_db()

    def _edit_pc_alias(self) -> None:
        if not self.db:
            return
        pc = self.db.get_pc_info()
        dlg = DarkPromptDialog("Псевдоним компьютера", f"Понятное имя для {pc['pc_system_name']}:", value=pc["pc_alias"], parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.set_pc_alias(dlg.value_text())
            self._refresh_top_bar()

    def _open_journal(self) -> None:
        if self.db:
            ActionLogDialog(self.db.get_action_log(), self).exec()

    def _toggle_all_types(self) -> None:
        self.filter_mode = "types"
        self.active_types = set() if len(self.active_types) == 4 else {"image", "video", "audio", "other"}
        self._refresh_all_ui()

    def _toggle_type(self, k: str) -> None:
        self.filter_mode = "types"
        if k in self.active_types:
            self.active_types.remove(k)
        else:
            self.active_types.add(k)
        self._refresh_all_ui()

    def _open_ext_dialog(self) -> None:
        all_exts = sorted({f.get("ext", "") for f in self.files_cache if f.get("ext")})
        if not self.active_exts:
            self.active_exts = set(all_exts)
        dlg = ExtFilterDialog(all_exts, self.active_exts, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.filter_mode = "exts"
            self.active_exts = dlg.selected_exts()
            self._refresh_all_ui()

    def _toggle_status_eye(self, k: str) -> None:
        if k in self.visible_statuses:
            self.visible_statuses.remove(k)
        else:
            self.visible_statuses.add(k)
        self._refresh_all_ui()

    def _solo_status(self, k: str) -> None:
        self.visible_statuses = {k}
        self._refresh_all_ui()

    def _toggle_all_statuses(self) -> None:
        self.visible_statuses = set() if len(self.visible_statuses) == 3 else {"new", "found", "not_found"}
        self._refresh_all_ui()

    def _refresh_attr_buttons(self) -> None:
        """Обновляет пастельную подсветку активных режимов (Все / Есть / Нет) в карточке атрибутов."""
        for ak, btns in self.attr_btns.items():
            cur = self.attr_filters.get(ak, "all")
            for mode, btn in btns.items():
                active = (mode == cur)
                if not active:
                    btn.setStyleSheet(
                        "QPushButton { background: #1e1e23; color: #9ca3af; border: 1px solid #35353c; border-radius: 5px; padding: 0 9px; font-size: 11px; } "
                        "QPushButton:hover { color: #e5e7eb; border-color: #52525b; background: #26262c; }"
                    )
                elif mode == "has":
                    btn.setStyleSheet(
                        "QPushButton { background: rgba(34, 197, 94, 40); color: #bbf7d0; border: 1px solid rgba(74, 222, 128, 140); "
                        "border-radius: 5px; padding: 0 9px; font-size: 11px; font-weight: 600; }"
                    )
                elif mode == "none":
                    btn.setStyleSheet(
                        "QPushButton { background: rgba(239, 68, 68, 40); color: #fecaca; border: 1px solid rgba(248, 113, 113, 140); "
                        "border-radius: 5px; padding: 0 9px; font-size: 11px; font-weight: 600; }"
                    )
                else:
                    btn.setStyleSheet(
                        "QPushButton { background: rgba(59, 130, 246, 38); color: #bfdbfe; border: 1px solid rgba(96, 165, 250, 140); "
                        "border-radius: 5px; padding: 0 9px; font-size: 11px; font-weight: 600; }"
                    )

    def _set_attr_filter(self, key: str, mode: str) -> None:
        self.attr_filters[key] = mode
        self._refresh_all_ui()

    def _reset_attr_filters(self) -> None:
        self.attr_filters = {"tags": "all", "date": "all", "desc": "all"}
        self._refresh_all_ui()

    def _on_rating_op_changed(self) -> None:
        self.rating_op = self.cb_rating_op.currentData() or ">="
        self._refresh_all_ui()

    def _set_rating_star_filter(self, n: int) -> None:
        self.no_rating_only = False
        self.rating_star = 0 if self.rating_star == n else n
        self._refresh_all_ui()

    def _toggle_no_rating(self) -> None:
        self.no_rating_only = not self.no_rating_only
        if self.no_rating_only:
            self.rating_star = 0
        self._refresh_all_ui()

    def _reset_rating_filter(self) -> None:
        self.rating_star = 0
        self.no_rating_only = False
        self.rating_op = ">="
        self.cb_rating_op.blockSignals(True)
        self.cb_rating_op.setCurrentIndex(0)
        self.cb_rating_op.blockSignals(False)
        self._refresh_all_ui()

    def _on_date_field_changed(self) -> None:
        self.date_field = self.cb_date_field.currentData() or "event"
        self.year_filter = self.month_filter = self.day_filter = "all"
        self._refresh_all_ui()

    def _set_quick_day(self, offset_days: int) -> None:
        iso = (datetime.now() - timedelta(days=offset_days)).strftime("%Y-%m-%d")
        self.date_field = "added"
        idx = self.cb_date_field.findData("added")
        if idx >= 0:
            self.cb_date_field.setCurrentIndex(idx)
        self.year_filter = self.month_filter = self.day_filter = "all"
        self.date_from = self.date_to = iso
        self.inp_date_from.set_iso_value(iso)
        self.inp_date_to.set_iso_value(iso)
        self._refresh_all_ui()

    def _on_year_changed(self) -> None:
        self.year_filter = self.cb_year.currentData() or "all"
        self.month_filter = self.day_filter = "all"
        self._refresh_all_ui()

    def _on_month_changed(self) -> None:
        self.month_filter = self.cb_month.currentData() or "all"
        self.day_filter = "all"
        self._refresh_all_ui()

    def _on_day_changed(self) -> None:
        self.day_filter = self.cb_day.currentData() or "all"
        self._refresh_all_ui()

    def _on_date_range_changed(self) -> None:
        self.date_from = self.inp_date_from.iso_value()
        self.date_to = self.inp_date_to.iso_value()
        self._refresh_all_ui()

    def _reset_date_filter(self) -> None:
        self.year_filter = self.month_filter = self.day_filter = "all"
        self.date_from = self.date_to = ""
        self.inp_date_from.set_iso_value("")
        self.inp_date_to.set_iso_value("")
        self._refresh_all_ui()

    def _on_search_changed(self, txt: str) -> None:
        self.search_text = txt
        tokens = txt.split()
        last = tokens[-1] if tokens and txt and not txt.endswith(" ") else ""
        if last.startswith("#"):
            pref = last.lower()
            counts: Dict[str, int] = {}
            for f in self.files_cache:
                for h in extract_hashtags(f.get("description", "")):
                    if h.lower().startswith(pref):
                        counts[h] = counts.get(h, 0) + 1
            self.hashtag_suggest_list.clear()
            for h, c in sorted(counts.items(), key=lambda x: -x[1]):
                it = QListWidgetItem(f"{h}  ({c})")
                it.setData(Qt.ItemDataRole.UserRole, h)
                self.hashtag_suggest_list.addItem(it)
            self.hashtag_suggest_list.setVisible(bool(counts))
        else:
            self.hashtag_suggest_list.setVisible(False)
        self._refresh_query_bar()
        self._refresh_grid()
        self._refresh_right_panel()

    def _pick_hashtag_item(self, item: QListWidgetItem) -> None:
        h = item.data(Qt.ItemDataRole.UserRole)
        self.hashtag_suggest_list.setVisible(False)
        parts = self.inp_search.text().split()
        if parts and parts[-1].startswith("#"):
            parts.pop()
        self.inp_search.setText(" ".join(parts))
        self._toggle_search_hashtag(h)

    def _clear_search(self) -> None:
        self.inp_search.clear()
        self.hashtag_suggest_list.setVisible(False)

    def _toggle_tag_logic(self) -> None:
        self.tag_logic = "OR" if self.tag_logic == "AND" else "AND"
        self._refresh_all_ui()

    def _reset_all_filters(self) -> None:
        self.inp_search.clear()
        self.filter_mode = "types"
        self.active_types = {"image", "video", "audio", "other"}
        self.visible_statuses = {"new", "found", "not_found"}
        self.attr_filters = {"tags": "all", "date": "all", "desc": "all"}
        self.selected_tags.clear()
        self.negated_tags.clear()
        self.selected_hashtags.clear()
        self.negated_hashtags.clear()
        self.tag_logic = "AND"
        self._reset_rating_filter()
        self._reset_date_filter()
        self._refresh_all_ui()

    def _save_current_filter(self) -> None:
        if not self.db:
            return
        dlg = DarkPromptDialog("Сохранить фильтр", "Название пользовательского фильтра:", placeholder="Например: Отпуск 2024", parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            q = {
                "tags": list(self.selected_tags),
                "neg_tags": list(self.negated_tags),
                "hashtags": list(self.selected_hashtags),
                "neg_hashtags": list(self.negated_hashtags),
                "logic": self.tag_logic,
                "rating_op": self.rating_op,
                "rating_star": self.rating_star,
                "no_rating": self.no_rating_only,
                "date_field": self.date_field,
                "year": self.year_filter,
                "month": self.month_filter,
                "day": self.day_filter,
                "date_from": self.date_from,
                "date_to": self.date_to,
                "search": self.search_text,
                "attr_filters": dict(self.attr_filters),
            }
            self.db.save_filter(dlg.value_text(), q)
            self._refresh_left_panel()

    def _apply_saved_filter(self, q: Dict[str, Any]) -> None:
        valid = set(self.tags_map.keys())
        self.selected_tags = {x for x in q.get("tags", []) if x in valid}
        self.negated_tags = {x for x in q.get("neg_tags", []) if x in valid}
        self.selected_hashtags = set(q.get("hashtags", []))
        self.negated_hashtags = set(q.get("neg_hashtags", []))
        self.tag_logic = q.get("logic", "AND")
        self.rating_op = q.get("rating_op", ">=")
        ri = self.cb_rating_op.findData(self.rating_op)
        if ri >= 0:
            self.cb_rating_op.blockSignals(True)
            self.cb_rating_op.setCurrentIndex(ri)
            self.cb_rating_op.blockSignals(False)
        self.rating_star = int(q.get("rating_star", 0) or 0)
        self.no_rating_only = bool(q.get("no_rating", False))
        self.date_field = q.get("date_field", "event")
        self.year_filter = q.get("year", "all")
        self.month_filter = q.get("month", "all")
        self.day_filter = q.get("day", "all")
        self.date_from = q.get("date_from", "")
        self.date_to = q.get("date_to", "")
        saved_attr = q.get("attr_filters") or {}
        self.attr_filters = {
            k: saved_attr.get(k, "all") if saved_attr.get(k) in ("all", "has", "none") else "all"
            for k in ("tags", "date", "desc")
        }
        self.inp_date_from.set_iso_value(self.date_from)
        self.inp_date_to.set_iso_value(self.date_to)
        self.inp_search.setText(q.get("search", ""))
        self._refresh_all_ui()

    def _delete_saved_filter(self, sfid: str) -> None:
        if self.db:
            self.db.delete_saved_filter(sfid)
            self._refresh_left_panel()

    def _on_sort_changed(self) -> None:
        val = self.cb_sort.currentData() or "name_asc"
        if "_" in val:
            self.sort_by, self.sort_dir = val.rsplit("_", 1)
        self.cur_page = 1
        self._refresh_grid()

    def _set_view_mode(self, mode: str) -> None:
        self.view_mode = mode
        self._refresh_grid()

    def _toggle_focus_mode(self) -> None:
        self.focus_mode = not self.focus_mode
        self.left_scroll.setVisible(not self.focus_mode)
        self.right_scroll.setVisible(not self.focus_mode)
        self.btn_focus_mode.setStyleSheet(
            PILL_ASSIGN_QSS if self.focus_mode else self._pill_qss(False)
        )

    def _toggle_adv_date(self) -> None:
        self.adv_date_open = not self.adv_date_open
        self.adv_date_box.setVisible(self.adv_date_open)
        self.btn_adv_date.setText("⚙ Расширенный ▴" if self.adv_date_open else "⚙ Расширенный ▾")

    def _change_page(self, delta: int) -> None:
        self.cur_page = max(1, self.cur_page + delta)
        self._refresh_grid()

    def _on_page_size_changed(self) -> None:
        self.page_size = int(self.cb_page_size.currentData() or 100)
        self.cur_page = 1
        self._refresh_grid()

    def _on_lightbox_file_selected(self, fid: str) -> None:
        self.active_file_uuid = fid
        self.multi_select.clear()
        self._refresh_grid()
        self._refresh_right_panel()

    def _on_lightbox_export_finished(self, count: int, dest: str) -> None:
        DarkConfirmDialog("Экспорт завершён", f"Скопировано файлов: {count}\nПапка: {dest}", ok_text="Понятно", parent=self).exec()

    def _toggle_quick_preview(self) -> None:
        self.quick_preview_on = not self.quick_preview_on
        if not self.quick_preview_on:
            self._hover_open_timer.stop()
            self._close_all_hover_popups()
        self.btn_quick_prev.setStyleSheet(self._pill_qss(self.quick_preview_on))

    def _close_all_hover_popups(self) -> None:
        self.quick_popup.hide()
        if self._large_popup is not None:
            popup = self._large_popup
            self._large_popup = None
            try:
                if hasattr(popup, "cleanup"):
                    popup.cleanup()
                popup.close()
                popup.deleteLater()
            except Exception:
                pass

    def _on_card_hover_left(self) -> None:
        self._hover_open_timer.stop()
        self._hover_close_timer.start(180)

    def _check_close_hover_popup(self) -> None:
        pos = QCursor.pos()
        if self._large_popup is not None:
            try:
                if self._large_popup.isVisible() and self._large_popup.geometry().contains(pos):
                    self._hover_close_timer.start(180)
                    return
            except Exception:
                pass
        self._close_all_hover_popups()

    def _make_preview_host(self):
        from modules.sorter.logic_config import ConfigManager

        cfg = ConfigManager.load(sync_appcontext=False)
        w = int(cfg.get("hover_popup_w", 640))
        h = int(cfg.get("hover_popup_h", 520))

        class _ViewerProxy(QObject):
            selection_changed = pyqtSignal()

            def __init__(self, kb_widget, parent=None):
                super().__init__(parent)
                self._kb = kb_widget
                self.popup_size = QSize(w, h)
                self.file_rotations = {}

            def get_selected_files(self) -> List[str]:
                pool = self._kb.intake_items if self._kb.intake_items is not None else self._kb.files_cache
                return [
                    f.get("full_path", "")
                    for f in pool
                    if self._kb._file_id(f) in self._kb.multi_select and f.get("full_path")
                ]

            def is_file_selected(self, path: str) -> bool:
                return path in self.get_selected_files()

            def select_file_from_preview(self, path: str) -> None:
                pool = self._kb.intake_items if self._kb.intake_items is not None else self._kb.files_cache
                for f in pool:
                    if f.get("full_path") == path:
                        self._kb._toggle_card_check(self._kb._file_id(f))
                        self.selection_changed.emit()
                        break

            def update_item_preview(self, _path: str) -> None:
                pass

        class _HostProxy:
            def __init__(self, parent_widget, config_dict):
                self._w = parent_widget
                self.config = config_dict
                self.viewer = _ViewerProxy(parent_widget, parent_widget)

            def geometry(self):
                return self._w.window().geometry()

        return _HostProxy(self, cfg)

    def _on_card_hover(self, fid: str, global_pos: QPoint) -> None:
        self._hover_close_timer.stop()
        self._hover_open_timer.stop()

        self._pending_hover_fid = fid
        self._pending_hover_pos = global_pos
        from modules.sorter.logic_config import ConfigManager
        cfg = ConfigManager.load(sync_appcontext=False)
        delay_ms = max(0, int(float(cfg.get("hover_delay", 0.4)) * 1000))
        self._hover_open_timer.start(delay_ms)

    def _open_pending_hover_popup(self) -> None:
        if not self._pending_hover_fid or self._pending_hover_pos is None:
            return
        fid = self._pending_hover_fid
        global_pos = self._pending_hover_pos

        # Выделяем карточку после задержки hover_delay (как в Сортировщике)
        if self.active_file_uuid != fid:
            self.active_file_uuid = fid
            for i in range(self.grid_flow.count()):
                it = self.grid_flow.itemAt(i)
                w = it.widget() if it else None
                if isinstance(w, KBFileCardWidget):
                    w.set_active_state(w.file_uuid == fid, w.file_uuid in self.multi_select)
            self._refresh_right_panel()

        if not self.quick_preview_on:
            return
        pool = self._get_filtered_files()
        rec = next((f for f in pool if self._file_id(f) == fid), None)
        if not rec:
            return
        fp = rec.get("full_path", "")
        host = self._make_preview_host()
        pw = host.viewer.popup_size.width()
        ph = host.viewer.popup_size.height()
        if fp and safe_path_exists(fp):
            popup = None
            try:
                from modules.sorter.ui_preview_popup import LargePreviewPopup

                self._close_all_hover_popups()
                popup = LargePreviewPopup(fp, main_app=host, parent=self.window())
                popup.setFixedSize(pw, ph)
                x, y = global_pos.x(), global_pos.y()
                scr = QApplication.screenAt(global_pos) or QApplication.primaryScreen()
                if scr:
                    ag = scr.availableGeometry()
                    if x + pw > ag.right():
                        x = max(ag.left(), global_pos.x() - 192 - pw - 16)
                    if y + ph > ag.bottom():
                        y = max(ag.top(), ag.bottom() - ph - 8)
                popup.move(x, y)
                popup.show()
                self._large_popup = popup
                return
            except Exception as exc:
                import logging
                logging.exception(f"LargePreviewPopup error for {fp}: {exc}")
                if popup is not None:
                    try:
                        popup.cleanup()
                        popup.close()
                    except Exception:
                        pass
        self.quick_popup.show_file(rec, global_pos, pw, ph)

    def _on_card_clicked(self, fid: str, mods) -> None:
        if (mods & Qt.KeyboardModifier.ShiftModifier) and self.active_file_uuid:
            lst = self._get_filtered_files()
            ids = [self._file_id(x) for x in lst]
            if self.active_file_uuid in ids and fid in ids:
                i1, i2 = ids.index(self.active_file_uuid), ids.index(fid)
                for i in range(min(i1, i2), max(i1, i2) + 1):
                    self.multi_select.add(ids[i])
        elif mods & Qt.KeyboardModifier.ControlModifier:
            self._toggle_card_check(fid)
            return
        else:
            self.active_file_uuid = fid
        self._refresh_grid()
        self._refresh_right_panel()

    def _toggle_card_check(self, fid: str) -> None:
        if fid in self.multi_select:
            self.multi_select.remove(fid)
        else:
            self.multi_select.add(fid)
        self._refresh_grid()
        self._refresh_right_panel()

    def _select_all_filtered(self) -> None:
        for f in self._get_filtered_files():
            self.multi_select.add(self._file_id(f))
        self._refresh_grid()
        self._refresh_right_panel()

    def _clear_multi_select(self) -> None:
        self.multi_select.clear()
        self._refresh_grid()
        self._refresh_right_panel()

    def _step_file(self, delta: int) -> None:
        lst = self._get_filtered_files()
        if not lst:
            return
        ids = [self._file_id(x) for x in lst]
        cur = ids.index(self.active_file_uuid) if self.active_file_uuid in ids else 0
        self.active_file_uuid = ids[(cur + delta) % len(ids)]
        self._refresh_grid()
        self._refresh_right_panel()

    def _on_table_cell_clicked(self, row: int, _col: int) -> None:
        it = self.table_view.item(row, 0)
        if it:
            self.active_file_uuid = it.data(Qt.ItemDataRole.UserRole)
            self._refresh_right_panel()

    def _on_table_cell_dbl(self, row: int, _col: int) -> None:
        it = self.table_view.item(row, 0)
        if it:
            self._open_file_external(it.data(Qt.ItemDataRole.UserRole))

    def _open_card_context_menu(self, fid: str, global_pos: QPoint) -> None:
        self.active_file_uuid = fid
        menu = QMenu(self)
        menu.setStyleSheet(f"QMenu {{ background: #26262a; color: #eee; border: 1px solid #4b4b52; }} QMenu::item:selected {{ background: #2563eb; }}")
        act_open = menu.addAction("▶ Открыть файл")
        act_copy = menu.addAction("📋 Копировать файл в буфер")
        act_reveal = menu.addAction("📂 Показать в Проводнике")
        act_del = menu.addAction("🗑 Удалить из БД")
        chosen = menu.exec(global_pos)
        if chosen == act_open:
            self._open_file_external(fid)
        elif chosen == act_copy:
            self._copy_active_file()
        elif chosen == act_reveal:
            self._reveal_active_file()
        elif chosen == act_del:
            self._delete_active_from_db()

    def _find_by_id(self, fid: str) -> Optional[Dict[str, Any]]:
        pool = self.intake_items if self.intake_items is not None else self.files_cache
        return next((f for f in pool if self._file_id(f) == fid), None)

    def _open_file_external(self, fid: str) -> None:
        rec = self._find_by_id(fid)
        if rec and rec.get("full_path") and safe_path_exists(rec["full_path"]):
            QDesktopServices.openUrl(QUrl.fromLocalFile(rec["full_path"]))

    def _copy_active_file(self) -> None:
        if self.active_file_uuid:
            rec = self._find_by_id(self.active_file_uuid)
            if rec and rec.get("full_path"):
                copy_file_to_clipboard(rec["full_path"])

    def _reveal_active_file(self) -> None:
        if not self.active_file_uuid:
            return
        rec = self._find_by_id(self.active_file_uuid)
        fp = rec.get("full_path", "") if rec else ""
        if fp and safe_path_exists(fp):
            reveal_in_explorer(fp)

    def _exclude_active_file(self) -> None:
        if self.active_file_uuid:
            self._exclude_file(self.active_file_uuid)

    def _exclude_file(self, fid: str) -> None:
        if self.intake_items is not None:
            self.intake_items = [f for f in self.intake_items if self._file_id(f) != fid]
            self._refresh_all_ui()

    def _delete_active_from_db(self) -> None:
        if not self.active_file_uuid or not self.db:
            return
        rec = self._find_by_id(self.active_file_uuid)
        if not rec or not rec.get("uuid"):
            return
        dlg = DarkConfirmDialog(
            "Удалить файл из базы знаний",
            f"Запись файла «{rec['file_name']}» будет удалена из БД (сам файл на диске не удаляется).",
            ok_text="Удалить из БД", danger=True, parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.delete_file(rec["uuid"])
            if self.intake_items is not None:
                self.intake_items = [f for f in self.intake_items if f.get("uuid") != rec["uuid"]]
            self._reload_from_db()

    def _load_hq_image_pixmap(self, path: str) -> Optional[QPixmap]:
        clean = strip_long_path_prefix(path)
        try:
            reader = QImageReader(clean)
            reader.setAutoTransform(True)
            orig = reader.size()
            if orig.isValid() and (orig.width() > 800 or orig.height() > 800):
                reader.setScaledSize(orig.scaled(800, 800, Qt.AspectRatioMode.KeepAspectRatio))
            img = reader.read()
            if not img.isNull():
                return QPixmap.fromImage(img)
        except Exception:
            pass
        try:
            from PIL import Image, ImageOps

            with Image.open(ensure_long_path(clean)) as pil_img:
                pil_img = ImageOps.exif_transpose(pil_img)
                pil_img.thumbnail((800, 800), Image.Resampling.LANCZOS)
                if pil_img.mode != "RGBA":
                    pil_img = pil_img.convert("RGBA")
                data = pil_img.tobytes("raw", "RGBA")
                qimg = QImage(data, pil_img.width, pil_img.height, pil_img.width * 4, QImage.Format.Format_RGBA8888).copy()
                return QPixmap.fromImage(qimg)
        except Exception:
            return None

    def _render_inspector_preview(self) -> None:
        if self._active_preview_pm and not self._active_preview_pm.isNull():
            w = max(200, self.lbl_prev_img.width() - 4 if self.lbl_prev_img.width() > 40 else 340)
            h = max(80, self.preview_height - 4)
            self.lbl_prev_img.setPixmap(
                self._active_preview_pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        else:
            self.lbl_prev_img.clear()
            self.lbl_prev_img.setText(self._active_preview_ext or "FILE")

    def _start_video_frame_worker(self) -> None:
        if not self._pending_video_req:
            return
        fid, fp = self._pending_video_req
        if fid != self._active_preview_fid:
            return
        if self._video_frame_worker and self._video_frame_worker.isRunning():
            self._video_frame_worker.requestInterruption()
        worker = KBVideoFrameWorker(fid, fp, self)
        worker.frame_ready.connect(self._on_video_frame_ready)
        self._video_frame_worker = worker
        worker.start()

    def _on_video_frame_ready(self, fid: str, data: bytes) -> None:
        if fid != self._active_preview_fid:
            return
        pm = QPixmap()
        if pm.loadFromData(data):
            self._active_preview_pm = pm
            self._render_inspector_preview()

    def _apply_preview_height(self, height: int, save_to_db: bool = True) -> None:
        h = max(100, min(420, int(height)))
        self.preview_height = h
        self.lbl_prev_img.setFixedHeight(h)
        self._render_inspector_preview()
        if save_to_db and self.db:
            self.db.set_meta_value("preview_height", str(h))

    def update_ui_text(self) -> None:
        self.lbl_title.setText(AppContext.tr("tab_knowledge_base"))

    def closeEvent(self, event) -> None:
        self._hover_open_timer.stop()
        self._hover_close_timer.stop()
        self._video_frame_timer.stop()
        self._close_all_hover_popups()
        self.lightbox_view.stop_media()
        if self._video_frame_worker and self._video_frame_worker.isRunning():
            try:
                self._video_frame_worker.requestInterruption()
                self._video_frame_worker.wait(1000)
            except Exception:
                pass
        for w in list(self._workers):
            try:
                w.requestInterruption()
                w.wait(1000)
            except Exception:
                pass
        super().closeEvent(event)
