import json
import os
import sys
from pathlib import Path

import pytest


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

qt_widgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
QApplication = qt_widgets.QApplication
QWidget = qt_widgets.QWidget

from core.foxair_phnix_core import RegisterMap
from dialogs.offline_register_browser_dialog import OfflineRegisterBrowserDialog


MAIN_MAP_PATH = ROOT / "data/foxair_phnix_registers.json"
DISPLAY_MAP_PATH = ROOT / "data/foxair_phnix_display_registers.json"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class MainWindowStub(QWidget):
    def __init__(self):
        super().__init__()
        self.settings = {}
        self.register_defs = json.loads(MAIN_MAP_PATH.read_text(encoding="utf-8"))
        self.display_regmap = RegisterMap(str(DISPLAY_MAP_PATH))

    def current_device_model(self):
        return "foxair_green_gl9_1"

    def _save_settings(self, **_kwargs):
        pass


@pytest.fixture()
def browser(qapp):
    main_window = MainWindowStub()
    dialog = OfflineRegisterBrowserDialog(main_window)
    yield dialog
    dialog.close()
    main_window.close()


def _search(dialog, text, *, regex=False):
    dialog.regex_cb.setChecked(regex)
    dialog.search_edit.setText(text)
    return {item["reg"] for item in dialog._filtered_items()}


def test_wp_browser_collects_every_numeric_mapping_entry(browser):
    expected = {int(key) for key in browser.main_window.register_defs if str(key).isdigit()}

    assert browser.search_edit.text() == ""
    assert {item["reg"] for item in browser._filtered_items()} == expected


@pytest.mark.parametrize(
    ("query", "expected_reg"),
    [("8801", 8801), ("0x2261", 8801), ("2261", 8801), ("2133", 2133), ("H31", 1041)],
)
def test_wp_search_supports_addresses_hex_and_existing_codes(browser, query, expected_reg):
    assert expected_reg in _search(browser, query)


def test_wp_search_includes_note_and_shows_it_in_description(browser):
    # This phrase occurs in register 1022's note, but not in its other fields.
    assert 1022 in _search(browser, "Reverse-Engineering")
    item = next(item for item in browser._filtered_items() if item["reg"] == 1022)

    assert "Notiz:" in item["detail"]
    assert "Reverse-Engineering" in item["detail"]


@pytest.mark.parametrize("backend, can_read", [("standard_modbus", True), ("warmlink_raw", False), ("display_modbus", False)])
def test_diagnostic_browser_reads_only_on_the_user_bus(browser, monkeypatch, backend, can_read):
    reads = []
    monkeypatch.setattr(browser.main_window, "current_backend_key", lambda: backend, raising=False)
    monkeypatch.setattr(browser.main_window, "send_read_request", lambda *args, **kwargs: reads.append(args), raising=False)
    assert _search(browser, "^6020 ", regex=True) == {6020}
    browser.table.setCurrentCell(0, 0)
    assert browser.read_btn.isEnabled() is can_read
    assert not browser.write_btn.isEnabled()
    browser.read_selected()
    assert reads == ([(6020, 1)] if can_read else [])


def test_display_search_supports_decimal_and_hex_addresses(browser):
    browser.source_combo.setCurrentIndex(browser.source_combo.findData("display"))

    assert 3001 in _search(browser, "3001")
    assert 3001 in _search(browser, "0x0BB9")
    assert 3001 in _search(browser, "0BB9")


def test_regex_search_remains_available(browser):
    assert 1041 in _search(browser, r"^1041\s+0x411\s+411.*H31", regex=True)


@pytest.mark.parametrize(
    ("query", "expected_reg"),
    [
        ("P200", 1022), ("R200", 1212), ("R201", 1213), ("R202", 1214),
        ("R204", 1235), ("R205", 1353), ("R206", 1354), ("R207", 1355),
        ("T200", 2060), ("T201", 2054), ("T202", 2059),
        ("T203", 2029), ("T204", 2030), ("T205", 2031),
    ],
)
def test_wp_browser_searches_and_displays_local_codes(browser, query, expected_reg):
    assert expected_reg in _search(browser, query)
    item = next(item for item in browser._filtered_items() if item["reg"] == expected_reg)
    assert item["code"] == query
    assert any(
        browser.table.item(row, 0).text() == str(expected_reg)
        and browser.table.item(row, 1).text() == query
        for row in range(browser.table.rowCount())
    )


def test_wp_browser_local_code_regex_and_original_code_search(browser):
    assert 1212 in _search(browser, r"\bR200\b", regex=True)
    assert 2060 in _search(browser, "2060")
