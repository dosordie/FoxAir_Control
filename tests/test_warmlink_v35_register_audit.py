"""Desktop regression coverage for #214 using synthetic values and a fake bus."""
import pytest

from cloud.cloud_write_helpers import cloud_code_for_register, validate_cloud_commands
from cloud.mapping_audit import audit_cloud_mappings
from cloud.register_resolver import resolve_cloud_field, resolve_cloud_register
from cloud.warmlink_644_catalog import WARMLINK_644_APP_FAULTS
from cloud.warmlink_codes import cloud_hint, code_display_name
from cloud.warmlink_value_translator import translate_cloud_value
from core.foxair_phnix_core import (
    decode_contact_bits, format_register_value, update_register_byte, validate_register_write_value,
)
from test_cloud_single_read_and_values import CloudWindow, cloud_row
from test_register_engineering_v35 import DEFS, REGMAP, decoded_response
from test_warmlink_request_scheduler import application, response, window


@pytest.mark.parametrize("addr, word, display", [
    (1388, 0xFFE7, "-2.5 K"), (2058, 0xFFF4, "-1.2 °C"), (2130, 0xFFFF, "-0.1 °C"),
    (2160, 0xFFF1, "-1.5 °C"), (2163, 75, "75 %"), (2179, 583, "58.3 % rF"),
    (2150, 2, "0x0002"), (2169, 47, "0x002F"),
])
def test_modbus_decodes_registers_with_expected_units(addr, word, display):
    reg = decoded_response(addr, word)
    assert reg.local_raw_value == word
    assert reg.display_value == display


@pytest.mark.parametrize("addr, code, value, display", [
    (1388, "DP2", -2.5, "-2.5 K"), (1389, "DP3", 5, "5 K"),
    (2058, "T09", -2.5, "-2.5 °C"), (2130, "T46", -2.5, "-2.5 °C"),
    (2163, "Zone 2 Mixing Valve", 75, "75 %"), (2179, "DP5", 58.3, "58.3 % rF"),
])
def test_cloud_engineering_values_are_not_rescaled(addr, code, value, display):
    unit = "°C" if code in {"DP2", "DP3", "DP5"} else ""
    translated = translate_cloud_value(code, value, DEFS[str(addr)], cloud_hint(code), {"dataType": "TEMP", "unit": unit})
    assert translated.raw == value
    assert translated.display == display


@pytest.mark.parametrize("addr, valid, invalid", [
    (1387, (0, 1, 2), (-1, 3, 65536)), (1388, (-100, 0xFF9C, 100), (-101, 101)),
    (1389, (40, 250), (39, 251)), (1429, (0, 1), (2,)),
    (1464, (20, 600), (19, 601)), (1465, (0, 250), (-1, 251)),
    (1466, (200, 800), (0, 199, 801)), (1476, (5, 60), (0, 4, 61)),
    (1491, (0, 1), (2,)), (1080, (0, 1, 100), (-1, 101)),
])
def test_local_enum_and_engineering_bounds(addr, valid, invalid):
    info = REGMAP.get(addr)
    for word in valid:
        assert validate_register_write_value(word, info) == word
    for word in invalid:
        with pytest.raises(ValueError):
            validate_register_write_value(word, info)


@pytest.mark.parametrize("addr, low, high, bad_low, bad_high", [
    (1467, 1, 2, 3, 3), (1481, 1, 1, 2, 2), (1486, 1, 1, 2, 2), (1492, 1, 75, 2, 101),
])
def test_each_packed_byte_preserves_the_neighbor_even_if_legacy_value_is_unusual(addr, low, high, bad_low, bad_high):
    info = REGMAP.get(addr)
    assert update_register_byte(info, 0xAABB, "low", low) == 0xAA00 | low
    assert update_register_byte(info, 0xAABB, "high", high) == high << 8 | 0xBB
    for position, bad in [("low", bad_low), ("high", bad_high), ("high", -1)]:
        with pytest.raises(ValueError):
            update_register_byte(info, 0xAABB, position, bad)
    with pytest.raises(ValueError):
        update_register_byte(info, None, "low", low)
    with pytest.raises(ValueError):
        validate_register_write_value(0x0101, info)
    labels = [field["code"] for field in DEFS[str(addr)]["byte_fields"].values()]
    assert all(label in decoded_response(addr, high << 8 | low).display_value for label in labels)


@pytest.mark.parametrize("position, byte, expected", [("low", 1, 0xA501), ("high", 75, 0x4B09)])
def test_standard_modbus_packed_write_requires_a_fresh_matching_response(window, position, byte, expected):
    window.backend_combo.setCurrentIndex(window.backend_combo.findData("standard_modbus"))
    messages = []
    window.write_packed_register_field(1492, position, byte, 1, messages.append)
    assert not window._apply_pending_read_response(response(window, 0xDDCC, slave=1))
    window.worker._flush_write_queue()
    assert window._test_transmitted[-1][:6] == bytes.fromhex("01 03 05 D4 00 01")
    assert window.send_read_request(1001, 1, 1) is None
    assert not window._apply_pending_read_response(response(window, 0xDDEE, slave=2))
    assert len(window._test_transmitted) == 1
    assert window._apply_pending_read_response(response(window, 0xA509, slave=1))
    window.worker._flush_write_queue()
    assert window._test_transmitted[-1][:4] == bytes.fromhex("01 06 05 D4")
    assert int.from_bytes(window._test_transmitted[-1][4:6], "big") == expected
    assert "gesendet" in messages[-1]


def test_packed_write_times_out_without_writing_and_other_transports_are_read_only(window):
    with pytest.raises(ValueError, match="Standard-Modbus"):
        window.write_packed_register_field(1467, "low", 1, 0x63, lambda message: None)
    window.backend_combo.setCurrentIndex(window.backend_combo.findData("standard_modbus"))
    messages = []
    window.write_packed_register_field(1467, "low", 1, 1, messages.append)
    window.worker._flush_write_queue()
    window.pending_read_requests[0]["time"] -= 100
    window._check_pending_read_timeouts()
    assert not window._apply_pending_read_response(response(window, 0xAABB, slave=1))
    assert len(window._test_transmitted) == 1
    assert "abgebrochen" in messages[-1]


def test_packed_write_cannot_use_a_baseline_from_a_different_unit(window):
    window.backend_combo.setCurrentIndex(window.backend_combo.findData("standard_modbus"))
    messages = []
    window.write_packed_register_field(1467, "low", 1, 1, messages.append)
    window.worker._flush_write_queue()
    window.unit_spin.setValue(2)
    window._apply_pending_read_response(response(window, 0xAABB, slave=1))
    window.worker._flush_write_queue()
    assert len(window._test_transmitted) == 1
    assert "abgebrochen" in messages[-1]


def test_model_sensor_fault_and_missing_values():
    t55 = REGMAP.get(2068)
    assert "Nicht verfügbar" in format_register_value(0, t55, {1036: 0})
    assert "Nicht verfügbar" in format_register_value(217, t55)
    assert format_register_value(217, t55, {1036: 3}).startswith("0x00D9")
    assert "Nicht verfügbar" in format_register_value(123, REGMAP.get(2160), {1069: 2})
    assert "Sensor" in format_register_value(123, REGMAP.get(2162), {1069: 5, 2086: 0x4000})
    assert "0 mehrdeutig" in format_register_value(0, REGMAP.get(2161))
    assert "Feuchtewert" in format_register_value(100, REGMAP.get(2180), {2179: 9})
    assert "Ungültiger" in format_register_value(1010, REGMAP.get(2179), {1387: 2})
    for live in ({"stale": True}, {"cached": True}, {"currentEmpty": True}):
        unavailable = translate_cloud_value("DP5", 50, DEFS["2179"], cloud_hint("DP5"), live)
        assert unavailable.raw is None and "Nicht verfügbar" in unavailable.display
    assert translate_cloud_value("DP5", None, DEFS["2179"]).raw is None


def test_cloud_main_table_updates_valid_diagnostics_to_unavailable(application):
    window = CloudWindow()
    window.apply_cloud_rows_to_main([cloud_row(2, "DP1"), cloud_row(53.4, "DP5")])
    assert window.cloud_overlay_by_reg[2179]["engineering_value"] == 53.4
    window.apply_cloud_rows_to_main([cloud_row("", "DP5", supported=False)])
    assert window.cloud_overlay_by_reg[2179]["engineering_value"] is None
    assert window.register_table.item(window.table_rows[2179], 7).text() == "Nicht verfügbar"
    window.deleteLater()


def test_full_bit_maps_faults_and_status_are_read_only():
    for addr in (2018, 2019, 2034):
        info = REGMAP.get(addr)
        assert set(info.bit_map) == set(range(16))
        assert info.dtype == "BITFIELD"
    assert "Zonenpumpe 1" in decoded_response(2018, 0x0100).display_value
    assert "O26" in decoded_response(2018, 0x0400).display_value
    assert "HYD61" in decoded_response(2018, 0x0006).display_value
    assert REGMAP.get(2019).bit_map[3] == "O04 Lüfter Niedriggeschwindigkeitsausgang"
    assert REGMAP.get(2019).bit_map[1] == "Reserviert"
    assert REGMAP.get(2019).bit_map[15] == "O23 WW-Tank-Elektroheizung"
    contacts = decode_contact_bits(0x7400)
    assert contacts[10][3] == "Aus" and contacts[11][3] == "Ein"
    assert contacts[12][3] == contacts[13][3] == "Ein"
    assert contacts[14][3] == contacts[15][3] == "–"
    assert "DP3" in decoded_response(2088, 0x0020).display_value
    assert "Taupunktsensorfehler" in decoded_response(2088, 0x0040).display_value
    assert "E122" in decoded_response(2086, 0x8000).display_value
    for address in (2018, 2019, 2034, 2068, 2086, 2088, 2150, 2160, 2161, 2162, 2163, 2169, 2178, 2179, 2180):
        with pytest.raises(ValueError, match="nur lesbar"):
            validate_register_write_value(1, REGMAP.get(address))


def test_cloud_mapping_keeps_firmware_codes_and_field_values_independent():
    assert DEFS["1046"]["code"] == "H37" and DEFS["1048"]["code"] == ""
    assert cloud_hint("H37")["reported_address"] == 1048
    assert resolve_cloud_register("H37", cloud_hint("H37")) is None
    assert resolve_cloud_register("H99", cloud_hint("H99")) == 1046
    assert DEFS["1463"]["code"] == "H101" and resolve_cloud_register("H51", cloud_hint("H51")) == 1463
    assert DEFS["1031"]["type"] == "TEMP05" and DEFS["1031"]["step"] == "0.5"
    assert "Medium" in DEFS["1337"]["name"]
    assert resolve_cloud_register("P17", cloud_hint("P17")) == 1476
    assert "Suction" in WARMLINK_644_APP_FAULTS["P17"]["app_label"]
    assert "Kurbelgehäuseheizung" in resolve_cloud_field("O12", cloud_hint("O12"))["name"]
    assert cloud_hint("O12")["bit"] == 11 and cloud_hint("S06")["bit"] == 5
    assert resolve_cloud_register("O12", cloud_hint("O12")) is None
    for code in ("O04", "O27", "O28", "S11", "T55", "T99", "2150"):
        assert not resolve_cloud_field(code, cloud_hint(code))
        assert resolve_cloud_register(code, cloud_hint(code)) is None
    for code in ("H37", "H99", "Z23", "Z24", "P18", "Z25", "A46", "A47", "H54", "R85", "P17", "DP1", "O25"):
        with pytest.raises(ValueError, match="nicht freigegeben"):
            validate_cloud_commands(((code, "1"),))
    assert cloud_code_for_register(1467) is None
    z24 = translate_cloud_value("Z24", 2, cloud_hint=cloud_hint("Z24"))
    assert z24.display == "2 = Manuell AUS"
    r85 = translate_cloud_value("R85", 7.5, cloud_hint=cloud_hint("R85"))
    assert r85.display == "7.5"


def test_audit_compares_explicit_metadata_without_filling_missing_fields():
    rows = [
        {"num": "A46", "address": "1486-L", "dataType": "ENUM", "rangeEnd": "1"},
        {"code": "A47", "address": "1486_H", "dataType": "ENUM", "rangeEnd": "2"},
        {"code": "DP5", "address": 2179, "dataType": "TEMP", "unit": "°C"},
    ]
    report = audit_cloud_mappings(rows)
    assert not report["errors"]
    a46, a47, dp5 = [item["fields"] for item in report["metadata_differences"]]
    assert a46["address"] == a47["address"] == "match"
    assert a46["rangeEnd"] == "match" and a47["rangeEnd"] == "differs"
    assert a46["enum"] == a46["signedness"] == "unverified"
    assert dp5["dataType"] == "match" and dp5["unit"] == "differs"


@pytest.mark.parametrize(("code", "register", "name"), [
    ("D17", 1122, "Verdampfertemperatur für das Abtauende"),
    ("D18", 1123, "Verteilertemperatur für das Abtauende"),
])
def test_german_defrost_end_names_match_on_local_and_cloud_only_rows(application, code, register, name):
    assert DEFS[str(register)]["name"] == code_display_name(code) == name
    window = CloudWindow()
    window.apply_cloud_rows_to_main([cloud_row("10", code)])
    assert window.latest_regs[register].name == name
    window.deleteLater()
