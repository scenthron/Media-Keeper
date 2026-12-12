import os
import re
import sys

import pytest

SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from PyQt6.QtWidgets import QApplication
from config import AppContext


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_sorter_sort_combo_populated_and_retranslated(qapp):
    from modules.sorter.ui_main import SorterModule

    prev_lang = AppContext.LANG
    module = None
    try:
        AppContext.LANG = "RU"
        module = SorterModule()
        assert module.cb_sort is not None
        assert module.cb_sort.count() == 9

        expected_keys = [
            "name_asc", "name_desc", "type_asc",
            "size_desc", "size_asc",
            "mtime_desc", "mtime_asc",
            "ctime_desc", "ctime_asc",
        ]
        actual_keys = [module.cb_sort.itemData(i) for i in range(module.cb_sort.count())]
        assert actual_keys == expected_keys

        # Переключаем на size_desc и проверяем пересборку при смене языка
        idx_size = expected_keys.index("size_desc")
        module.cb_sort.setCurrentIndex(idx_size)
        ru_text = module.cb_sort.currentText()
        assert "Размер" in ru_text

        AppContext.LANG = "EN"
        module.update_ui_text()
        assert module.cb_sort.count() == 9
        assert module.cb_sort.currentData() == "size_desc"
        assert "Size" in module.cb_sort.currentText()

        AppContext.LANG = "RU"
        module.update_ui_text()
        assert module.cb_sort.count() == 9
        assert module.cb_sort.currentData() == "size_desc"
        assert "Размер" in module.cb_sort.currentText()
    finally:
        AppContext.LANG = prev_lang
        if module is not None:
            module.close()
            module.deleteLater()


def test_ffmpeg_error_detail_parsing():
    from modules.editor.video.worker import ConversionWorker
    from modules.editor.video.worker_editor import VideoEditorWorker

    prev_lang = AppContext.LANG
    try:
        AppContext.LANG = "RU"
        conv_worker = ConversionWorker([], {})
        editor_worker = VideoEditorWorker({})

        for worker in (conv_worker, editor_worker):
            msg_perm = worker._parse_ffmpeg_error_detail(
                ["[out#0/mp4] Error opening output D:/test.mp4: Permission denied"],
                returncode=4294967283,
            )
            assert "Permission denied" in msg_perm
            assert "icacls" in msg_perm
            assert "Low Mandatory Level" in msg_perm

            msg_eacces = worker._parse_ffmpeg_error_detail([], returncode=-13)
            assert "EACCES" in msg_eacces

            msg_dll = worker._parse_ffmpeg_error_detail([], returncode=-1073741502)
            assert "0xC0000142" in msg_dll
            assert "Low Mandatory Level" in msg_dll

            msg_dll_unsigned = worker._parse_ffmpeg_error_detail([], returncode=3221225794)
            assert "0xC0000142" in msg_dll_unsigned

            assert worker._parse_ffmpeg_error_detail(["some random log"], returncode=1) == ""
    finally:
        AppContext.LANG = prev_lang


def test_all_referenced_svg_icons_exist():
    icons_dir = os.path.join(SRC_DIR, "icons")
    existing_icons = {
        name for name in os.listdir(icons_dir)
        if name.lower().endswith(".svg")
    }

    # Известный легаси-фолбэк (ветка else в ui_editor.py:425, если отсутствует основная иконка loop)
    known_legacy_fallbacks = {"refresh.svg"}

    pattern = re.compile(r"""['"]([a-zA-Z0-9_\-]+\.svg)['"]""")
    missing: dict[str, list[str]] = {}

    for root, dirs, files in os.walk(SRC_DIR):
        dirs[:] = [
            d for d in dirs
            if d not in ("__pycache__", "tests", ".mediakeeper")
        ]
        for filename in files:
            if not filename.endswith(".py"):
                continue
            full_path = os.path.join(root, filename)
            rel_path = os.path.relpath(full_path, SRC_DIR)
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                for line_no, line in enumerate(f, start=1):
                    if "temp_dir" in line:
                        continue
                    for match in pattern.finditer(line):
                        icon_name = match.group(1)
                        if icon_name in known_legacy_fallbacks:
                            continue
                        if icon_name not in existing_icons:
                            missing.setdefault(icon_name, []).append(f"{rel_path}:{line_no}")

    assert not missing, (
        "Найдены ссылки на отсутствующие SVG-иконки в src/icons/: "
        + ", ".join(f"{name} ({', '.join(refs[:3])})" for name, refs in sorted(missing.items()))
    )


def test_shared_styled_components_and_qss_loader(qapp):
    from modules.shared.style_loader import load_qss
    from modules.shared.ui_components import (
        StyledCheckBox, StyledSpinBox, StyledDoubleSpinBox, StyledComboBox
    )

    assert load_qss("slider_blue.qss")
    assert load_qss("styled_checkbox.qss")
    assert load_qss("styled_spinbox.qss")
    assert load_qss("styled_combobox.qss")

    cb = StyledCheckBox("Test")
    sp_no_btn = StyledSpinBox(0, 10, show_buttons=False, height=34)
    dsp = StyledDoubleSpinBox(0.0, 1.0, step=0.05, decimals=3, height=30)
    combo = StyledComboBox(height=30)

    assert sp_no_btn.height() == 34
    assert dsp.decimals() == 3
    assert dsp.height() == 30
    assert combo.height() == 30
    assert "{{" not in cb.styleSheet()
    assert "{{" not in sp_no_btn.styleSheet()
    assert "{{" not in combo.styleSheet()

    for w in (cb, sp_no_btn, dsp, combo):
        w.deleteLater()


def test_main_imports_without_circular_error():
    import subprocess

    result = subprocess.run(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, {SRC_DIR!r}); import main"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, f"Ошибка импорта main.py:\n{result.stderr}"
