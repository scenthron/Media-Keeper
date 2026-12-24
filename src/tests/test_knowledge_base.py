"""Тесты для модуля Базы знаний (KnowledgeBaseDB, схема, миграции, теги и ленивая вкладка)."""

import os
import sqlite3
import time

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from modules.knowledge_base.db_schema import (
    CURRENT_SCHEMA_VERSION,
    DEFAULT_TAG_GROUPS,
    DEFAULT_TAGS,
    MAX_PC_ROOTS_HISTORY,
    KnowledgeBaseDB,
    SchemaVersionError,
)
from modules.knowledge_base.ui_main import KnowledgeBaseModule


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        app.setStyle("Fusion")
    return app


def test_db_init_and_defaults(tmp_path):
    db_file = tmp_path / "family.mkdb"
    db = KnowledgeBaseDB(str(db_file))

    meta = db.get_meta()
    assert meta["schema_version"] == str(CURRENT_SCHEMA_VERSION)
    assert "app_version" in meta

    groups, subgroups, tags = db.get_tag_tree()
    assert len(groups) == len(DEFAULT_TAG_GROUPS)
    assert len(tags) == len(DEFAULT_TAGS)
    assert subgroups == []


def test_db_rejects_future_schema_version(tmp_path):
    db_file = tmp_path / "future.mkdb"
    KnowledgeBaseDB(str(db_file))

    with sqlite3.connect(str(db_file)) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?);",
            (str(CURRENT_SCHEMA_VERSION + 10),),
        )

    with pytest.raises(SchemaVersionError):
        KnowledgeBaseDB(str(db_file))


def test_db_auto_migration_creates_backup(tmp_path):
    db_file = tmp_path / "old.mkdb"
    KnowledgeBaseDB(str(db_file))

    with sqlite3.connect(str(db_file)) as conn:
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '0');")

    db = KnowledgeBaseDB(str(db_file))
    assert db.get_meta()["schema_version"] == str(CURRENT_SCHEMA_VERSION)
    assert os.path.exists(f"{db_file}.v0.bak")


def test_pc_roots_limit_and_crud(tmp_path):
    db_file = tmp_path / "pcs.mkdb"
    db = KnowledgeBaseDB(str(db_file))

    # Создаём больше MAX_PC_ROOTS_HISTORY уникальных ПК
    for i in range(MAX_PC_ROOTS_HISTORY + 3):
        pc_id = f"PC-{i}"
        db.add_pc_root(str(tmp_path / f"root_{i}"), pc_id=pc_id)
        # Небольшой сдвиг last_used_at для детерминированного порядка
        with db._connect() as conn:
            conn.execute(
                "UPDATE pc_roots SET last_used_at = ? WHERE pc_id = ?;",
                (f"2099-01-01 00:00:{i:02d}", pc_id),
            )

    all_pcs = db.get_all_pc_roots()
    assert len(all_pcs) == MAX_PC_ROOTS_HISTORY
    assert all_pcs[0]["pc_id"] == f"PC-{MAX_PC_ROOTS_HISTORY + 2}"

    roots = db.add_pc_root(str(tmp_path / "extra"), pc_id=all_pcs[0]["pc_id"])
    assert len(roots) == 2
    roots = db.remove_pc_root(str(tmp_path / "extra"), pc_id=all_pcs[0]["pc_id"])
    assert len(roots) == 1


def test_normalized_directories_and_file_crud(tmp_path):
    db_file = tmp_path / "files.mkdb"
    db = KnowledgeBaseDB(str(db_file))

    shared_dir = tmp_path / "photos"
    shared_dir.mkdir()
    f1 = shared_dir / "a.jpg"
    f2 = shared_dir / "b.jpg"

    uid1 = db.upsert_file(
        {
            "fast_hash": "hash1",
            "size": 100,
            "mime_type": "image",
            "ext": "jpg",
            "full_path": str(f1),
            "rating": 4,
            "event_year": "2026",
            "description": "Поездка #море",
        },
        pc_id="MY-PC",
    )
    uid2 = db.upsert_file(
        {
            "fast_hash": "hash2",
            "size": 200,
            "mime_type": "image",
            "ext": "jpg",
            "full_path": str(f2),
        },
        pc_id="MY-PC",
    )

    with db._connect() as conn:
        dirs = conn.execute("SELECT * FROM directories WHERE pc_id = 'MY-PC';").fetchall()
        assert len(dirs) == 1

    files = db.get_all_files(pc_id="MY-PC")
    assert len(files) == 2
    by_id = {f["uuid"]: f for f in files}
    assert by_id[uid1]["rating"] == 4
    assert by_id[uid1]["full_path"] == os.path.normpath(str(f1))

    with pytest.raises(ValueError):
        db.update_file_fields(uid1, rating=6)

    db.update_file_fields(uid1, rating=5, description="Обновлено")
    new_loc = tmp_path / "moved" / "a_renamed.jpg"
    db.update_file_location(uid1, str(new_loc), pc_id="MY-PC")

    updated = {f["uuid"]: f for f in db.get_all_files(pc_id="MY-PC")}[uid1]
    assert updated["rating"] == 5
    assert updated["file_name"] == "a_renamed.jpg"
    assert updated["full_path"] == os.path.normpath(str(new_loc))

    db.delete_file(uid2)
    assert len(db.get_all_files(pc_id="MY-PC")) == 1


def test_tags_subgroups_and_saved_filters_cascade(tmp_path):
    db_file = tmp_path / "tags.mkdb"
    db = KnowledgeBaseDB(str(db_file))

    gid = db.create_group("Путешествия", icon="✈️", color="#10b981")
    sgid = db.create_subgroup(gid, "Европа", icon="🏰", color="#60a5fa")
    tid1 = db.create_tag(gid, "Париж", icon="🗼", style="background:#ec4899", subgroup_uuid=sgid)
    tid2 = db.create_tag(gid, "Рим", icon="🏛", style="background:#f59e0b")

    fuid = db.upsert_file({"fast_hash": "h1", "file_name": "trip.jpg", "full_path": str(tmp_path / "trip.jpg")})
    db.assign_tag([fuid], tid1)
    db.assign_tag([fuid], tid2)

    sfid = db.save_filter("Поездки", {"tags": [tid1, tid2], "neg_tags": [tid1]})
    assert len(db.get_saved_filters()) == 1

    # Удаляем tid1 — должен каскадно удалиться из file_tags и saved_filters
    affected = db.delete_tag(tid1)
    assert affected == 1

    f = db.get_all_files()[0]
    assert f["tags"] == [tid2]

    sf = db.get_saved_filters()[0]
    assert sf["query"]["tags"] == [tid2]
    assert sf["query"]["neg_tags"] == []

    db.unassign_tag([fuid], tid2)
    assert db.get_all_files()[0]["tags"] == []

    db.delete_saved_filter(sfid)
    assert db.get_saved_filters() == []


def test_kb_widget_smoke(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(KnowledgeBaseModule, "_cfg_path", lambda self: str(tmp_path / "kb_settings.ini"))

    db_file = tmp_path / "ui_test.mkdb"
    widget = KnowledgeBaseModule()
    # По договорённости при старте список баз пуст и база не выбрана
    assert widget.db is None
    assert widget.known_dbs == []

    widget._open_db(str(db_file))
    assert widget.db is not None
    assert len(widget.known_dbs) == 1
    widget.update_ui_text()

    # Проверка drop-зоны папок поиска
    folder = tmp_path / "photos_root"
    folder.mkdir()
    widget._on_drop_scope_folders([str(folder)])
    roots = widget.db.get_pc_info()["roots"]
    assert os.path.normpath(str(folder)) in roots

    # Проверка немедленного применения приоритета групп на карточки при перемещении группы
    old_first_gid = widget.groups_cache[0]["uuid"]
    old_second_gid = widget.groups_cache[1]["uuid"]
    widget._move_group(old_second_gid, -1)
    assert widget.groups_cache[0]["uuid"] == old_second_gid
    assert widget.card_tag_priority[old_second_gid] == 0
    assert widget.card_tag_priority[old_first_gid] == 1

    # Удаление последней базы из списка: файл на диске остаётся, база становится не выбрана
    widget._remove_active_db_from_list()
    assert widget.db is None
    assert widget.known_dbs == []
    assert os.path.exists(str(db_file))
    assert widget.btn_add_intake.isEnabled() is False
    # Защита от дурака: без активной БД добавление файлов на разбор блокируется
    from modules.knowledge_base.ui_dialogs import DarkConfirmDialog
    called_warn = []
    monkeypatch.setattr(DarkConfirmDialog, "exec", lambda self_dlg: called_warn.append(True) or 0)
    from modules.knowledge_base.worker_scan import KBIntakeWorker
    widget._start_intake_paths([str(tmp_path / "any.jpg")])
    assert called_warn == [True]
    assert not any(isinstance(w, KBIntakeWorker) for w in widget._workers)
    assert widget.intake_items is None

    # По умолчанию сортировка по имени (чтобы при назначении тега карточка не упрыгивала в конец)
    assert widget.sort_by == "name"
    host = widget._make_preview_host()
    assert host.viewer.get_selected_files() == []

    # Проверка отсутствия наложения карточек в FlowLayout и переключения активной карточки в режиме разбора
    widget.resize(1200, 800)
    widget.show()
    widget.intake_items = [
        {"uuid": "", "full_path": f"C:/tmp/f{i}.jpg", "file_name": f"f{i}.jpg", "size": 100, "mime_type": "image", "ext": ".jpg", "tags": []}
        for i in range(7)
    ]
    widget.active_file_uuid = "C:/tmp/f0.jpg"
    widget._refresh_all_ui()
    qapp.processEvents()
    positions = [widget.grid_flow.itemAt(i).widget().pos() for i in range(7)]
    assert len({(p.x(), p.y()) for p in positions}) == 7

    second_card = widget.grid_flow.itemAt(1).widget()
    assert second_card.file_uuid == "C:/tmp/f1.jpg"
    widget._on_card_clicked(second_card.file_uuid, Qt.KeyboardModifier.NoModifier)
    assert widget.active_file_uuid == "C:/tmp/f1.jpg"
    assert widget.lbl_insp_name.text() == "f1.jpg"

    # По умолчанию F1 включён; наведение не переключает файл мгновенно (ждёт hover_delay), а после таймера активирует
    assert widget.quick_preview_on is True
    widget._on_card_hover("C:/tmp/f2.jpg", second_card.pos())
    assert widget.active_file_uuid == "C:/tmp/f1.jpg"
    widget._hover_open_timer.stop()
    widget._open_pending_hover_popup()
    assert widget.active_file_uuid == "C:/tmp/f2.jpg"
    assert widget.lbl_insp_name.text() == "f2.jpg"
    assert widget.cb_ev_year.findData("1850") >= 0

    # Назначение тега 3-му файлу в режиме разбора не должно сбрасывать активный выбор на 1-й файл
    widget._open_db(str(tmp_path / "tag_stay.mkdb"))
    widget.intake_items = [
        {"uuid": "", "full_path": f"C:/tmp/m{i}.jpg", "file_name": f"m{i}.jpg", "size": 100, "mime_type": "image", "ext": ".jpg", "tags": []}
        for i in range(4)
    ]
    widget.active_file_uuid = "C:/tmp/m2.jpg"
    widget._refresh_all_ui()
    tid = widget.tags_cache[0]["uuid"]
    widget._add_tag_to_targets(tid)
    assert widget.intake_items[2]["uuid"]
    assert widget.active_file_uuid == widget.intake_items[2]["uuid"]
    assert widget.lbl_insp_name.text() == "m2.jpg"

    # В режиме разбора глазик статуса должен скрывать файлы в БД (found), а attr_filters фильтровать по атрибутам
    assert len(widget._get_filtered_files()) == 4
    widget._toggle_status_eye("found")
    filtered_after_hide = widget._get_filtered_files()
    assert len(filtered_after_hide) == 3
    assert all(f["file_name"] != "m2.jpg" for f in filtered_after_hide)
    widget._toggle_status_eye("found")

    # Проверка фильтров атрибутов (без дублирования оценки ★; по умолчанию >=)
    assert set(widget.attr_btns.keys()) == {"tags", "date", "desc"}
    assert widget.rating_op == ">="
    assert widget.cb_rating_op.currentData() == ">="
    widget.intake_items[0]["description"] = "Заметка без тегов"
    widget._set_attr_filter("desc", "has")
    widget._set_attr_filter("tags", "none")
    attr_res = widget._get_filtered_files()
    assert [f["file_name"] for f in attr_res] == ["m0.jpg"]
    # Клик по чипу в верхней полосе поиска сбрасывает соответствующий атрибут в "all"
    attr_pills = [
        widget.chips_flow.itemAt(i).widget()
        for i in range(widget.chips_flow.count())
        if hasattr(widget.chips_flow.itemAt(i).widget(), "text") and "Заметка: Есть" in widget.chips_flow.itemAt(i).widget().text()
    ]
    assert len(attr_pills) == 1
    attr_pills[0].click()
    assert widget.attr_filters["desc"] == "all"
    assert widget.attr_filters["tags"] == "none"
    widget._reset_attr_filters()
    assert len(widget._get_filtered_files()) == 4

    # Проверка кнопки "Из файла" и восстановления комбобоксов даты при переключении файлов
    widget.intake_items[1]["file_modified_at"] = "2025-09-15"
    widget._on_card_clicked("C:/tmp/m1.jpg", Qt.KeyboardModifier.NoModifier)
    widget._copy_date_from_file_btn()
    m1_uuid = widget.intake_items[1]["uuid"]
    assert widget.cb_ev_year.currentData() == "2025"
    assert widget.cb_ev_month.currentData() == "09"
    assert widget.cb_ev_day.currentData() == "15"
    widget._on_card_clicked("C:/tmp/m0.jpg", Qt.KeyboardModifier.NoModifier)
    assert widget.cb_ev_year.currentData() == ""
    widget._on_card_clicked(m1_uuid, Qt.KeyboardModifier.NoModifier)
    assert widget.cb_ev_year.currentData() == "2025"
    assert widget.cb_ev_month.currentData() == "09"
    assert widget.cb_ev_day.currentData() == "15"

    # Проверка регулировки высоты превью разделителем и сохранения в .mkdb
    widget._apply_preview_height(260, save_to_db=True)
    assert widget.lbl_prev_img.height() == 260
    assert widget.db.get_meta()["preview_height"] == "260"

    widget._open_db(str(tmp_path / "tag_stay.mkdb"))
    assert widget.preview_height == 260
    assert widget.lbl_prev_img.height() == 260

    # Проверка приоритета превью: сначала оригинал с диска (600x400), при отсутствии — мелкий thumbnail_blob (64x40)
    from PyQt6.QtCore import QBuffer
    from PyQt6.QtGui import QImage
    hq_img = tmp_path / "hq_photo.png"
    QImage(600, 400, QImage.Format.Format_RGB32).save(str(hq_img))
    tiny_buf = QBuffer()
    tiny_buf.open(QBuffer.OpenModeFlag.WriteOnly)
    QImage(64, 40, QImage.Format.Format_RGB32).save(tiny_buf, "PNG")
    tiny_blob = bytes(tiny_buf.data())

    widget.intake_items = [
        {"uuid": "", "full_path": str(hq_img), "file_name": "hq_photo.png", "size": 1000, "mime_type": "image", "ext": ".png", "tags": [], "thumbnail_blob": tiny_blob},
        {"uuid": "", "full_path": str(tmp_path / "missing.png"), "file_name": "missing.png", "size": 1000, "mime_type": "image", "ext": ".png", "tags": [], "thumbnail_blob": tiny_blob},
    ]
    widget._on_card_clicked(str(hq_img), Qt.KeyboardModifier.NoModifier)
    assert widget._active_preview_pm is not None
    assert widget._active_preview_pm.width() == 600
    widget._on_card_clicked(str(tmp_path / "missing.png"), Qt.KeyboardModifier.NoModifier)
    assert widget._active_preview_pm is not None
    assert widget._active_preview_pm.width() == 64

    # Проверка новых функций v1.18: фильтр тегов слева, быстрый ввод тега, единая сортировка, пагинация, Лайтбокс, Чистая галерея и Расширенный фильтр дат
    t0 = widget.tags_cache[0]
    widget._on_filter_tag_left(t0["uuid"])
    assert t0["uuid"] in widget.selected_tags
    widget._toggle_negate_tag(t0["uuid"])
    assert t0["uuid"] in widget.negated_tags
    widget._toggle_negate_tag(t0["uuid"])
    assert t0["uuid"] not in widget.negated_tags

    widget._on_card_clicked(str(hq_img), Qt.KeyboardModifier.NoModifier)
    widget.inp_quick_tag.setText(t0["name"][:3])
    widget._on_quick_tag_enter()
    assert t0["uuid"] in widget.intake_items[0]["tags"]

    widget.cb_sort.setCurrentIndex(widget.cb_sort.findData("size_desc"))
    assert widget.sort_by == "size" and widget.sort_dir == "desc"

    assert widget.adv_date_box.isVisible() is False
    widget._toggle_adv_date()
    assert widget.adv_date_box.isVisible() is True

    widget.page_size = 1
    widget._refresh_grid()
    assert widget.grid_flow.count() == 1
    widget._change_page(1)
    assert widget.cur_page == 2

    widget._set_view_mode("lightbox")
    assert widget.lightbox_view.isVisible() is True
    assert widget.pager_bar.isVisible() is False
    widget.lightbox_view.step(1)
    widget._set_view_mode("grid")
    assert widget.lightbox_view.isVisible() is False

    widget._toggle_focus_mode()
    assert widget.focus_mode is True
    assert widget.left_scroll.isVisible() is False
    assert widget.right_scroll.isVisible() is False
    widget._toggle_focus_mode()

    widget.close()
    widget.deleteLater()


def test_video_thumbnail_extraction(tmp_path):
    import cv2
    import numpy as np
    from modules.knowledge_base.worker_scan import extract_file_metadata

    vid_path = tmp_path / "sample.avi"
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (160, 120))
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    frame[:, :] = (40, 180, 90)
    for _ in range(5):
        writer.write(frame)
    writer.release()

    meta = extract_file_metadata(str(vid_path), skip_hash_if_offline=False)
    assert meta["mime_type"] == "video"
    assert meta["width"] == 160
    assert meta["height"] == 120
    assert meta["thumbnail_blob"] is not None
    assert len(meta["thumbnail_blob"]) > 100
