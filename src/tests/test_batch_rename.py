import os
import pytest
from PyQt6.QtWidgets import QApplication
from modules.sorter.ui_dialog_batch_rename import BatchRenameDialog, MAX_BATCH_RENAME_FILES


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_batch_rename_zero_padding_and_conflicts(qapp, tmp_path):
    assert MAX_BATCH_RENAME_FILES == 999

    # 1. < 10 файлов -> 1 цифра (_1, _2, _3)
    files_3 = [str(tmp_path / f"img_{i}.jpg") for i in range(3)]
    for p in files_3:
        open(p, "wb").close()

    dlg3 = BatchRenameDialog(files_3)
    dlg3.inp_base.setText("Фото")
    assert dlg3.has_errors is False
    assert [os.path.basename(dlg3.target_paths[p]) for p in files_3] == [
        "Фото_1.jpg", "Фото_2.jpg", "Фото_3.jpg"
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
    busy = tmp_path / "Фото_2.jpg"
    open(busy, "wb").close()
    dlg_conf = BatchRenameDialog(files_3)
    dlg_conf.inp_base.setText("Фото")
    assert dlg_conf.has_errors is True
    assert dlg_conf.btn_ok.isEnabled() is False

    dlg_conf.chk_skip_busy.setChecked(True)
    assert dlg_conf.has_errors is False
    assert dlg_conf.btn_ok.isEnabled() is True
    assert [os.path.basename(dlg_conf.target_paths[p]) for p in files_3] == [
        "Фото_1.jpg", "Фото_3.jpg", "Фото_4.jpg"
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
