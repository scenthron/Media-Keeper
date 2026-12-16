import os
import pytest
from PyQt6.QtWidgets import QApplication
from modules.sorter.ui_dialog_batch_rename import BatchRenameDialog, MAX_BATCH_RENAME_FILES


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_batch_rename_zero_padding_and_conflicts(qapp, tmp_path):
    assert MAX_BATCH_RENAME_FILES == 999

    # 1. С включёнными ведущими нулями (по умолчанию) < 100 файлов -> 2 цифры (01, 02, 03), снятие/повторное включение обновляет и пример, и таблицу
    files_3 = [str(tmp_path / f"img_{i}.jpg") for i in range(3)]
    for p in files_3:
        open(p, "wb").close()

    dlg3 = BatchRenameDialog(files_3)
    dlg3.inp_base.setText("Фото")
    assert dlg3.has_errors is False
    assert "Фото_01.jpg" in dlg3.lbl_sample.text()
    assert [os.path.basename(dlg3.target_paths[p]) for p in files_3] == [
        "Фото_01.jpg", "Фото_02.jpg", "Фото_03.jpg"
    ]
    dlg3.chk_zero_pad.setChecked(False)
    assert "Фото_1.jpg" in dlg3.lbl_sample.text()
    assert [os.path.basename(dlg3.target_paths[p]) for p in files_3] == [
        "Фото_1.jpg", "Фото_2.jpg", "Фото_3.jpg"
    ]
    dlg3.chk_zero_pad.setChecked(True)
    assert "Фото_01.jpg" in dlg3.lbl_sample.text()
    assert [os.path.basename(dlg3.target_paths[p]) for p in files_3] == [
        "Фото_01.jpg", "Фото_02.jpg", "Фото_03.jpg"
    ]
    dlg3.close()

    # 2. 10..99 файлов -> 2 цифры (_01 .. _12)
    files_12 = [str(tmp_path / f"f_{i}.png") for i in range(12)]
    dlg12 = BatchRenameDialog(files_12)
    dlg12.inp_base.setText("Отпуск")
    assert os.path.basename(dlg12.target_paths[files_12[0]]) == "Отпуск_01.png"
    assert os.path.basename(dlg12.target_paths[files_12[11]]) == "Отпуск_12.png"
    dlg12.close()

    # 3. 100+ файлов -> 3 цифры (_001 .. _105)
    files_105 = [str(tmp_path / f"v_{i}.mp4") for i in range(105)]
    dlg105 = BatchRenameDialog(files_105)
    dlg105.inp_base.setText("Видео")
    assert os.path.basename(dlg105.target_paths[files_105[0]]) == "Видео_001.mp4"
    assert os.path.basename(dlg105.target_paths[files_105[99]]) == "Видео_100.mp4"
    dlg105.close()

    # 4. Конфликт с файлом на диске и пропуск занятых номеров
    busy = tmp_path / "Фото_02.jpg"
    open(busy, "wb").close()
    dlg_conf = BatchRenameDialog(files_3)
    dlg_conf.inp_base.setText("Фото")
    assert dlg_conf.has_errors is True
    assert dlg_conf.btn_ok.isEnabled() is False

    dlg_conf.chk_skip_busy.setChecked(True)
    assert dlg_conf.has_errors is False
    assert dlg_conf.btn_ok.isEnabled() is True
    assert [os.path.basename(dlg_conf.target_paths[p]) for p in files_3] == [
        "Фото_01.jpg", "Фото_03.jpg", "Фото_04.jpg"
    ]

    # 5. Запрещённые символы блокируют кнопку
    dlg_conf.inp_base.setText("Фото:2026")
    assert dlg_conf.has_errors is True
    assert dlg_conf.btn_ok.isEnabled() is False

    # 6. Длинное имя не сжимает поле ввода, а кнопки − / + меняют начальный номер
    dlg_conf.show()
    qapp.processEvents()
    w_before = dlg_conf.inp_base.width()
    dlg_conf.inp_base.setText("Очень_длинное_название_архива_которое_не_должно_сжимать_поле_ввода_2026")
    qapp.processEvents()
    assert dlg_conf.inp_base.width() == w_before
    dlg_conf.btn_inc_start.click()
    assert dlg_conf.sp_start.value() == 2
    dlg_conf.btn_dec_start.click()
    assert dlg_conf.sp_start.value() == 1
    dlg_conf.close()


def _make_dummy_video(path):
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (120, 90))
    frame = np.zeros((90, 120, 3), dtype=np.uint8)
    frame[:, :] = (20, 140, 220)
    for _ in range(6):
        writer.write(frame)
    writer.release()


def _make_sorter_harness(tmp_path, files):
    from PyQt6.QtCore import QUrl
    from PyQt6.QtMultimedia import QMediaPlayer
    from PyQt6.QtWidgets import QLabel, QWidget
    from modules.cleaner.ui_preview import CleanerPreviewWidget
    from modules.sorter.logic_files import FileOpsMixin, safe_relpath

    class _DummyTableView:
        def __init__(self, preview_w):
            self.preview_widget = preview_w
            self.hover_player = None
            self.large_preview_popup = None

        def _stop_hover_playback(self, force=True):
            pass

    class _DummyViewer:
        def __init__(self, preview_w):
            self.current_view_mode = 2
            self.grid_view = None
            self.list_view = _DummyTableView(preview_w)
            self.updated_paths = []

        def clear_scene_content(self):
            pass

        def update_file_path_in_view(self, old_p, new_p):
            self.updated_paths.append((old_p, new_p))

    class _Harness(QWidget, FileOpsMixin):
        def __init__(self):
            super().__init__()
            self.UNSORT_DIR = str(tmp_path)
            self.files_queue = [safe_relpath(p, str(tmp_path)) for p in files]
            self._raw_dir_files = [{"rel_path": r, "size": 100, "mtime": 0, "ctime": 0} for r in self.files_queue]
            self.history = []
            self._ignore_watcher = False
            self.lbl_filename = QLabel()
            self.media_player = QMediaPlayer()
            self.preview_w = CleanerPreviewWidget(self)
            self.viewer = _DummyViewer(self.preview_w)
            self.current_file_path = files[0]

        def show_current_file(self):
            pass

        def on_selection_changed(self):
            pass

        def _recreate_main_player(self):
            self.media_player.stop()
            self.media_player.setSource(QUrl())

    return _Harness()


def test_batch_rename_videos_active_players_and_cycle(qapp, tmp_path):
    from PyQt6.QtCore import QSize, QUrl
    from modules.sorter.thumbnail_loader import ThumbnailLoader

    v1 = tmp_path / "video_a.avi"
    v2 = tmp_path / "video_b.avi"
    v3 = tmp_path / "video_c.avi"
    for vp in (v1, v2, v3):
        _make_dummy_video(vp)

    files = [str(v1), str(v2), str(v3)]
    h = _make_sorter_harness(tmp_path, files)
    h.show()

    # Имитируем реальную нагрузку: основной плеер, табличное превью и генератор миниатюр открывают видео
    h.media_player.setSource(QUrl.fromLocalFile(str(v1)))
    h.media_player.play()
    h.preview_w.load_file(str(v2))
    ThumbnailLoader.inst().get_thumbnail(str(v3), QSize(128, 128))
    qapp.processEvents()

    # 1. Пакетное переименование с открытыми плеерами и фоновыми задачами
    targets = {
        str(v1): str(tmp_path / "СВО_Сербия_1.avi"),
        str(v2): str(tmp_path / "СВО_Сербия_2.avi"),
        str(v3): str(tmp_path / "СВО_Сербия_3.avi"),
    }
    ok = h._execute_batch_rename(targets, "msg_rename_fail")
    assert ok is True
    for dst in targets.values():
        assert os.path.exists(dst)
    assert len(h.history) == 1
    assert len(h.history[0]) == 3

    # 2. Перекрёстное переименование (1 -> 2, 2 -> 1)
    swap_targets = {
        str(tmp_path / "СВО_Сербия_1.avi"): str(tmp_path / "СВО_Сербия_2.avi"),
        str(tmp_path / "СВО_Сербия_2.avi"): str(tmp_path / "СВО_Сербия_1.avi"),
    }
    assert h._execute_batch_rename(swap_targets, "msg_rename_fail") is True
    assert os.path.exists(tmp_path / "СВО_Сербия_1.avi")
    assert os.path.exists(tmp_path / "СВО_Сербия_2.avi")

    h.media_player.stop()
    h.preview_w.stop_playback(True)
    h.close()


def test_table_stop_hover_cancels_debounce_timer(qapp, tmp_path):
    from modules.sorter.ui_table import TableModeContainer

    v1 = tmp_path / "debounce_vid.avi"
    _make_dummy_video(v1)

    tbl = TableModeContainer()
    tbl._on_current_item_changed(str(v1))
    assert tbl._preview_debounce_timer.isActive() is True
    assert tbl._pending_preview_path == str(v1)

    tbl._stop_hover_playback(force=True)
    assert tbl._preview_debounce_timer.isActive() is False
    assert tbl._pending_preview_path is None
    assert tbl.preview_widget.current_path is None
    tbl.close()


def test_batch_rename_locked_file_and_rollback(qapp, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    f1 = tmp_path / "a.jpg"
    f2 = tmp_path / "b.jpg"
    f1.write_bytes(b"111")
    f2.write_bytes(b"222")

    h = _make_sorter_harness(tmp_path, [str(f1), str(f2)])
    crit_calls = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **kw: crit_calls.append(a))

    # 1. Предпроверка блокировки: если 2-й файл заблокирован внешним процессом — 1-й даже не трогается
    monkeypatch.setattr("modules.sorter.workers.is_file_locked", lambda p: os.path.basename(p) == "b.jpg")
    targets = {str(f1): str(tmp_path / "new_1.jpg"), str(f2): str(tmp_path / "new_2.jpg")}
    assert h._execute_batch_rename(targets, "msg_rename_fail") is False
    assert len(crit_calls) == 1
    assert f1.exists() and f2.exists()
    assert not (tmp_path / "new_1.jpg").exists()

    # 2. Если ошибка WinError 32 произошла уже на этапе os.rename второго файла — первый откатывается обратно
    monkeypatch.setattr("modules.sorter.workers.is_file_locked", lambda p: False)
    real_rename = os.rename

    def _flaky_rename(src, dst):
        if "b.jpg" in src:
            err = PermissionError(13, "Locked")
            err.winerror = 32
            raise err
        real_rename(src, dst)

    monkeypatch.setattr(os, "rename", _flaky_rename)
    assert h._execute_batch_rename(targets, "msg_rename_fail") is False
    assert len(crit_calls) == 2
    assert f1.exists() and f2.exists()
    assert not (tmp_path / "new_1.jpg").exists()
    assert not any(p.name.startswith(".mk_tmp_") for p in tmp_path.iterdir())
    h.close()
