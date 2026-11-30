"""Audit every reviewed mapping through the actual MAIN projection path."""

import time

import pytest

from cloud.mapping_audit import audit_cloud_mappings
from cloud.register_resolver import (
    resolve_cloud_projection_register, resolve_cloud_register,
)
from cloud.warmlink_codes import (
    WARMLINK_644_DISCOVERY_CODES, WARMLINK_CLOUD_CODE_HINTS,
    WARMLINK_GL9_TESTED_UNSUPPORTED_CODES, cloud_hint, merged_cloud_metadata,
)
from core.foxair_phnix_core import DecodedRegister
from dialogs.cloud_dialog import WarmLinkCloudDialog
from test_cloud_single_read_and_values import application, CloudWindow, cloud_row
from test_cloud_polling import DialogWindow


CONFIRMED_CODES = sorted(
    code for code, hint in WARMLINK_CLOUD_CODE_HINTS.items()
    if hint.get("confidence") == "confirmed" and hint.get("modbus_register") is not None
)


@pytest.mark.parametrize("register,code,display,value,unit,local_raw,local_display", [
    (2065, "T49", "T49", -3.5, "°C", 98, "9.8 °C"),
    (2066, "T50", "T50", 19.8, "K", 98, "9.8 K"),
    (2067, "T51", "T51", 4.2, "K", 98, "9.8 K"),
    (2023, "T57", "T57", 610, "", 610, "610"),
    (2032, "T60", "T60", 1234, "h", 1234, "1234"),
    (2033, "T65", "T65", -2.5, "°C", 98, "9.8 °C"),
    (2060, "2060", "T200", 4.58, "COP", 458, "4.58"),
    (2054, "2054", "T201", 0.5, "kW", 5, "0.5 kW"),
    (2059, "2059", "T202", 2.6, "kW", 26, "2.6 kW"),
    (2029, "2029", "T203", 3.4, "A", 34, "3.4"),
    (2030, "2030", "T204", 0, "A", 0, "0.0"),
    (2031, "2031", "T205", 0, "A", 0, "0.0"),
])
def test_consolidated_t_routes_display_and_independent_scales(
        application, register, code, display, value, unit, local_raw, local_display):
    from cloud.cloud_write_helpers import cloud_code_for_register
    from cloud.mapping_validation import register_code_from_definition
    from dialogs.dialog_helpers import register_meta_parts

    window = CloudWindow()
    definition = window.register_defs[str(register)]
    assert definition["block"] == "T"
    assert register_meta_parts(definition)[1] == display
    assert register_code_from_definition(definition) == code
    assert cloud_code_for_register(register) == code
    assert cloud_code_for_register(register, require_write_allowed=True) is None
    assert resolve_cloud_register(code, cloud_hint(code)) == register
    assert code in WARMLINK_644_DISCOVERY_CODES
    window.apply_cloud_rows_to_main([cloud_row(str(value), code, dataType="TEMP")])
    sources = window.register_value_sources(register)
    assert sources.local_raw is None
    assert window.cloud_overlay_by_reg[register]["engineering_value"] == value
    assert sources.cloud_display == f"{value} {unit}".strip()
    info = window.regmap.get(register)
    local = DecodedRegister(0x63, register, 0, 3, local_raw, local_raw, "",
                            info.name, info.dtype, time.time())
    window._upsert_register_row(local, False)
    assert window.register_table.item(window.table_rows[register], 7).text().startswith(local_display)
    assert window.register_value_sources(register).local_raw == local_raw
    window.apply_cloud_rows_to_main([cloud_row(value, code, dataType="DIGI1", unit="live-unit")])
    assert window.register_value_sources(register).cloud_display == f"{value} live-unit"
    window.deleteLater()


def test_virtual_t_codes_never_enter_cloud_catalog_or_resolver():
    from cloud.register_resolver import current_register_definitions
    from cloud.warmlink_codes import ALL_WARMLINK_CLOUD_CODES, DEFAULT_WARMLINK_CLOUD_CODES
    from dialogs.dialog_helpers import register_meta_parts

    virtual = {f"T{i}" for i in range(200, 206)}
    for catalog in (WARMLINK_CLOUD_CODE_HINTS, WARMLINK_644_DISCOVERY_CODES,
                    ALL_WARMLINK_CLOUD_CODES, DEFAULT_WARMLINK_CLOUD_CODES):
        assert virtual.isdisjoint(catalog)
    for code in virtual | {"T55", "T58", "T59", "T99", "T101"}:
        assert resolve_cloud_register(code, cloud_hint(code)) is None
    labels = [register_meta_parts(d)[1] for d in current_register_definitions().values()
              if isinstance(d, dict) and d.get("block") == "T"]
    assert len(labels) == len(set(labels))


@pytest.mark.parametrize("code", CONFIRMED_CODES)
@pytest.mark.parametrize("local_present", [False, True], ids=["cloud-only", "local-overlay"])
def test_every_confirmed_mapping_projects_to_main(application, code, local_present):
    window = CloudWindow()
    hint = cloud_hint(code)
    register = hint["modbus_register"]
    assert str(register) in window.register_defs
    assert resolve_cloud_register(code, hint) == register
    assert resolve_cloud_projection_register(code, hint) == register
    assert window._validated_cloud_modbus_register(code, hint)[::2] == (register, "")
    if local_present:
        info = window.regmap.get(register)
        local = DecodedRegister(0x63, register, 0, 3, 4321, 4321, "local value",
                                info.name, info.dtype, time.time())
        window._upsert_register_row(local, changed=False)
        window.last_values[register] = 4321
    window.apply_cloud_rows_to_main([cloud_row(f"{1:016b}" if code == "hanControl" else "1", code)])
    assert window.cloud_overlay_by_reg[register]["code"] == code
    assert window.cloud_overlay_by_reg[register]["engineering_value"] == 1
    assert register in window.table_rows
    assert window.register_table.rowCount() == 1
    if local_present:
        assert window.latest_regs[register] is local
        assert window.last_values[register] == 4321
        assert window.register_value_sources(register).local_raw == 4321
    else:
        assert register not in window.last_values
        assert window.latest_regs[register].local_raw_value is None
        assert window.latest_regs[register].cloud_value == 1
    window.deleteLater()


def test_static_audit_reports_aliases_without_claiming_runtime_support():
    report = audit_cloud_mappings()
    assert not report["errors"]
    assert report["counts"]["confirmed_mapped"] == len(CONFIRMED_CODES)
    assert report["counts"]["supported"] is None
    assert report["counts"]["supported_unmapped"] is None
    assert all(entry["supported"] is None for entry in report["codes"])
    # The new KG codes map to previously confirmed numeric Cloud aliases
    # for MAIN 1256..1269. Keep this exact list an audited contract.
    assert report["aliases"] == [
        {"main_register": 1206, "codes": ["1206", "E03-3"]},
        {"main_register": 1208, "codes": ["1208", "E03-5"]},
        {"main_register": 1250, "codes": ["1250", "CP1-1"]},
        *({"main_register": register, "codes": [str(register), f"KG{register - 1255}"]}
          for register in range(1256, 1268)),
        {"main_register": 1268, "codes": ["1268", "KG13~KG28"]},
        {"main_register": 1269, "codes": ["1269", "KG29~KG44"]},
        {"main_register": 2029, "codes": ["2029", "InputCurrent1"]},
    ]


@pytest.mark.parametrize("alias", audit_cloud_mappings()["aliases"])
def test_aliases_keep_one_main_row_and_accept_each_code(application, alias):
    window = CloudWindow()
    register = alias["main_register"]
    codes = alias["codes"]
    window.apply_cloud_rows_to_main([cloud_row("7", code) for code in codes])
    assert window.register_table.rowCount() == 1
    assert window.cloud_overlay_by_reg[register]["code"] == codes[0]
    # A later single response from the other alias updates the same row.
    row = window.table_rows[register]
    window.apply_cloud_rows_to_main([cloud_row("8", codes[1])])
    assert window.register_table.rowCount() == 1
    assert window.table_rows[register] == row
    assert window.cloud_overlay_by_reg[register]["code"] == codes[1]
    assert window.cloud_overlay_by_reg[register]["engineering_value"] == 8
    window.deleteLater()


def test_audit_current_support_is_independent_of_mapping_and_historical_tests():
    report = audit_cloud_mappings([
        cloud_row("0", "2119"), cloud_row("35", "CP2-1"), cloud_row("512", "Fault8"),
        cloud_row("", "Switch2168", supported=False), cloud_row("1", "new-device-code"),
    ])
    entries = {entry["code"]: entry for entry in report["codes"]}
    assert not report["errors"]
    assert report["counts"]["supported"] == 4
    assert report["counts"]["supported_unmapped"] == 3
    assert entries["2119"]["gl9_tested_supported"] is True
    assert entries["2119"]["supported"] is True
    assert entries["2119"]["mapping_intentionally_absent"]
    assert entries["Switch2168"]["supported"] is False
    assert entries["CP1-4"]["supported"] is None
    assert not entries["new-device-code"]["known"]
    assert entries["new-device-code"]["mapping_missing"]


def test_audit_detects_broken_targets_and_unreviewed_numeric_aliases():
    report = audit_cloud_mappings(hints={
        "Fault1": {"confidence": "confirmed", "modbus_register": 2081},
        "2119": {"confidence": "confirmed", "modbus_register": 2119},
    }, register_defs={"2119": {"name": "Energy high"}}, discovery_codes=["2119", "Fault1"])
    assert {error["error"] for error in report["errors"]} == {
        "target_missing", "confirmed_mapping_unresolved",
    }
    assert report["counts"]["confirmed_mapped"] == 0


UNMAPPED_APP_CODES = ["CP1-4", *(f"CP2-{point}" for point in range(1, 8)),
                      "Zone 2 Curve Offset", "2119", "Switch2168"]


@pytest.mark.parametrize("code", UNMAPPED_APP_CODES)
def test_unmapped_app_codes_stay_in_discovery_without_main_guesses(application, code):
    assert code in WARMLINK_644_DISCOVERY_CODES
    assert merged_cloud_metadata(code)["app_known"]
    hint = cloud_hint(code)
    assert hint["mapping_intentionally_absent"]
    assert not hint["write_allowed"]
    assert "modbus_register" not in hint
    assert resolve_cloud_register(code, hint) is None
    assert resolve_cloud_projection_register(code, hint) is None
    window = CloudWindow()
    window.apply_cloud_rows_to_main([cloud_row("0", code)])
    assert not window.cloud_overlay_by_reg and not window.table_rows
    assert window.cloud_last_rows[0]["code"] == code
    window.deleteLater()


def test_supported_unmapped_values_remain_visible_in_cloud_dialog(application):
    window = DialogWindow()
    dialog = WarmLinkCloudDialog(window)
    dialog.tabs.setCurrentIndex(1)
    dialog.show()
    rows = [cloud_row("0", "2119"), cloud_row("35", "CP1-4"), cloud_row("40", "CP2-1")]
    dialog._on_data(rows)
    assert {row["code"] for row in dialog.data_rows} == {row["code"] for row in rows}
    assert set(dialog._data_codes) == {row["code"] for row in rows}
    assert not window.table_rows and not window.cloud_overlay_by_reg
    dialog.close()
    window.deleteLater()


def test_unobserved_923_code_is_not_in_644_catalog_or_mapping():
    assert "I28" not in WARMLINK_644_DISCOVERY_CODES
    assert not cloud_hint("I28")
    assert resolve_cloud_projection_register("I28", cloud_hint("I28")) is None


@pytest.mark.parametrize("code", ["H55", "T100", "T101"])
def test_ios308_observations_allow_queries_without_importing_923_mappings(code):
    assert code in WARMLINK_644_DISCOVERY_CODES
    metadata = cloud_hint(code)
    assert metadata["app_observation_only"] is True
    assert metadata["confidence"] == "unknown"
    assert metadata["write_allowed"] is False
    assert not metadata.get("modbus_register") and not metadata.get("unit")
    assert resolve_cloud_projection_register(code, metadata) is None


def test_sg_binary_word_and_distinct_numeric_cloud_code(application):
    assert "Switch2168" in WARMLINK_GL9_TESTED_UNSUPPORTED_CODES
    window = CloudWindow()
    window.apply_cloud_rows_to_main([
        cloud_row("0010110000000000", "S01~S10", dataType="BINARY"),
        cloud_row("3", "SG Status", dataType="DIGI1"),
        cloud_row("0", "2119", dataType="DIGI1"),
    ])
    assert window.cloud_overlay_by_reg[2034]["engineering_value"] == 0x2C00 == 11264
    assert window.cloud_overlay_by_reg[2133]["engineering_value"] == 3
    assert 2119 not in window.table_rows
    assert window.register_table.rowCount() == 2
    window.deleteLater()


@pytest.mark.parametrize(("code", "register", "live_value"), [("2115", 2115, 56), ("2116", 2116, 9)])
def test_pump_pwm_polling_and_zero_are_independent_of_modbus(application, code, register, live_value):
    from cloud.cloud_write_helpers import cloud_code_for_register
    from cloud.polling import CloudSession
    from cloud.warmlink_api import normalize_data_values

    window = CloudWindow()
    assert code in WARMLINK_644_DISCOVERY_CODES
    assert resolve_cloud_register(code, cloud_hint(code)) == register
    assert cloud_code_for_register(register, require_write_allowed=True) is None
    session = CloudSession()
    [missing] = normalize_data_values({"objectResult": []}, [code])
    assert missing["cloud_supported"] is None and missing["retry_when_empty"]
    session.classify([code], [missing])
    assert session.retry_codes == [code] and not session.live_codes
    window.apply_cloud_rows_to_main([missing])
    assert register not in window.table_rows

    live = cloud_row(str(live_value), code)
    session.merge([live])
    session.classify([code], [live])
    assert session.live_codes == [code]
    window.apply_cloud_rows_to_main([live])
    assert window.register_value_sources(register).cloud_engineering == live_value

    [zero] = normalize_data_values({"objectResult": [{"code": code, "value": 0}]}, [code])
    assert zero["supported"] and not zero["retry_when_empty"]
    session.merge([zero])
    session.classify([code], [zero])
    assert session.live_codes == [code]
    info = window.regmap.get(register)
    local = DecodedRegister(0x63, register, 0, 3, live_value, live_value, "",
                            info.name, info.dtype, time.time())
    window._upsert_register_row(local, False)
    window.apply_cloud_rows_to_main([session.rows[code]])
    assert window.register_table.rowCount() == 1
    sources = window.register_value_sources(register)
    assert sources.local_raw == live_value
    assert sources.cloud_engineering == 0 and sources.cloud_display == "0 %"

    session.merge([missing])
    assert session.rows[code]["currentEmpty"] and session.rows[code]["stale"]
    assert session.rows[code]["value"] == 0
    window.deleteLater()
