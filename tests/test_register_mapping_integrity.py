import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAIN_MAP_PATH = ROOT / "data/foxair_phnix_registers.json"
DISPLAY_MAP_PATH = ROOT / "data/foxair_phnix_display_registers.json"
DISPLAY_ONLY_REGISTERS = set(range(3001, 3022)) | {91105, 91108}


def _numeric_keys(data: dict) -> set[int]:
    return {int(key) for key in data if str(key).isdigit()}


def _load_static_maps() -> tuple[dict, dict]:
    main = json.loads(MAIN_MAP_PATH.read_text(encoding="utf-8"))
    display = json.loads(DISPLAY_MAP_PATH.read_text(encoding="utf-8"))
    return main, display


def test_main_and_display_register_maps_do_not_overlap():
    main, display = _load_static_maps()

    duplicate_registers = sorted(_numeric_keys(main) & _numeric_keys(display))

    assert duplicate_registers == []


def test_heater_minimum_is_documented_without_changing_raw_write_limits():
    from cloud.warmlink_codes import code_name
    from core.foxair_phnix_core import RegisterMap, format_register_value, validate_register_write_value

    main, _display = _load_static_maps()
    knowledge = json.loads((ROOT / "data/foxair_phnix_knowledge.json").read_text(encoding="utf-8"))
    for address, code in {1049: "A31", 1050: "A32", 1063: "A33", 1031: "A35", 1032: "H18", 1173: "R35", 1231: "R45", 1126: "D21"}.items():
        entry = main[str(address)]
        assert entry["code"] == code and entry["name"].startswith("E-Heizer ")
        assert code_name(code) == entry["name"]
        assert entry["description"] and knowledge[str(address)]["description"]
    assert main["1031"]["type"] == "TEMP05"
    assert knowledge["1050"]["effective_min"] == {"value": 10, "unit": "min", "firmware": "V3.5"}
    info = RegisterMap(str(MAIN_MAP_PATH)).get(1050)
    assert format_register_value(5, info) == "5 min"
    assert validate_register_write_value(5, info) == 5


def test_user_modbus_diagnostics_keep_missing_values_distinct_from_zero():
    from core.foxair_phnix_core import RegisterMap, format_register_value, validate_register_write_value

    regmap = RegisterMap(str(MAIN_MAP_PATH))
    for address in (2110, 6012, 6020, 6023, 6039, 6088, 6089):
        info = regmap.get(address)
        with pytest.raises(ValueError, match="nur lesbar"):
            validate_register_write_value(0, info)
        if address != 2110:
            assert info.metadata["interface"] == "direct_user_modbus"
    flow = regmap.get(6020)
    assert format_register_value(0x7FFF, flow) == "Nicht verfügbar"
    assert format_register_value(0, flow) == "0.00 m³/h"
    assert "Moduskonflikt" in format_register_value(16, regmap.get(6012))
    assert format_register_value(100, regmap.get(6023)) == "100 %"


def test_register_map_ignores_known_json_comment_metadata(tmp_path):
    from core.foxair_phnix_core import RegisterMap

    mapping_path = tmp_path / "registers.json"
    mapping_path.write_text(
        json.dumps({"_comment": "metadata only", "1001": {"name": "Known", "type": "RAW"}}),
        encoding="utf-8",
    )

    regmap = RegisterMap(str(mapping_path))

    assert 1001 in regmap.items
    assert len(regmap.items) == 1


def test_register_map_rejects_unexpected_non_numeric_keys(tmp_path):
    from core.foxair_phnix_core import RegisterMap

    mapping_path = tmp_path / "registers.json"
    mapping_path.write_text(
        json.dumps({"213X": {"name": "Typo", "type": "RAW"}}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Invalid register map key '213X'"):
        RegisterMap(str(mapping_path))


def test_backend_register_map_separation_uses_actual_loaded_maps():
    from core.foxair_phnix_core import RegisterMap

    main = RegisterMap(str(MAIN_MAP_PATH))
    display = RegisterMap(str(DISPLAY_MAP_PATH))

    # Warmlink and Standard-Modbus pass only MainWindow.regmap into ReaderWorker.
    warmlink_regs = set(main.items)
    standard_modbus_regs = set(main.items)

    assert DISPLAY_ONLY_REGISTERS.isdisjoint(warmlink_regs)
    assert DISPLAY_ONLY_REGISTERS.isdisjoint(standard_modbus_regs)

    # Modbus Display keeps normal WP registers in the main map and display-only
    # / virtual registers in the separate display map.
    assert set(range(3012, 3022)).issubset(display.items)
    assert {91105, 91108}.issubset(display.items)
    assert {2122, 2133}.issubset(main.items)
    assert set(range(3012, 3022)).isdisjoint(main.items)
    assert {2122, 2124}.isdisjoint(display.items)


def test_fw33_confirmed_register_metadata_and_interface_boundary():
    main, _display = _load_static_maps()

    sg01_values = main["1334"]["value_map"]
    assert set(sg01_values) == {str(value) for value in range(8)}
    assert sg01_values["3"] == "Klassisch: Modbus 8801 / 4 Zustände"
    assert sg01_values["4"] == "AI Saving / Remote Energy Control"
    assert all(str(value) in sg01_values for value in (5, 6, 7))
    assert main["2019"]["bit_map"]["0"] == "O01 Kompressor läuft"
    assert main["2019"]["bit_map"]["2"] == "O03 Lüfter aktiv"
    assert main["2057"]["name"] == "T35 / AC Input Current"
    assert main["2071"]["name"] == "Kompressor-Sollfrequenz"
    assert "Parameterblock" in main["2109"]["name"]
    assert main["2109"]["type"] == "BITFIELD"
    assert main["2136"]["type"] == "TEMP1"
    assert main["2137"]["type"] == main["2138"]["type"] == "POWER_KW_X10"
    assert main["2125"]["name"] == "Energiezähler elektrisch Warmwasser - High"
    assert main["2126"]["name"] == "Energiezähler elektrisch Warmwasser - Low"
    assert main["2127"]["name"] == "Energiezähler Wärmemenge Warmwasser - High"
    assert main["2128"]["name"] == "Energiezähler Wärmemenge Warmwasser - Low"
    assert main["2178"]["type"] == main["2180"]["type"] == "TEMP1"
    assert main["2179"]["type"] == "DIGI5"
    assert main["2179"]["unit"] == "% rF"

    # The newer mapping documents the direct-only virtual SG input explicitly;
    # backend gating is handled by the SG editor rather than by hiding metadata.
    assert main["8801"]["name"] == "Virtueller SG-Ready Eingang"


def test_fw34_external_outdoor_sensor_metadata_and_fallback():
    main, _display = _load_static_maps()

    selector = main["1463"]
    assert selector["code"] == "H101"
    assert selector["value_map"]["0"].startswith("Normaler/interner AT-Fühler T04")
    assert selector["value_map"]["1"].startswith("Externer AT-Fühler aktiv")
    assert "fällt die Regelung auf T04 zurück" in selector["description"]
    assert main["2033"]["name"] == "optionaler zweiter Außentemperaturfühler"
    assert main["2034"]["bit_map"]["5"] == "S06 Fernheizung/Kühlung / Remote Heat-Cool"
    assert main["2034"]["bit_map"]["3"] == "S04 Überhitzungsschalter elektrischer Heizer"
    assert "2033=409,1 ohne bestätigte Einheit" in main["2088"]["description"]
    assert main["2048"]["name"] == "Verwendete Außentemperatur / Outdoor temperature in use"
    assert "including fallback" in main["2048"]["description_en"]


def test_parameter_names_keep_technical_details_out_of_display_titles():
    main, _display = _load_static_maps()
    assert main["1356"]["name"] == "Gehäusewannenheizung Außentemperaturgrenze"
    assert "D30, Register 1437" in main["1356"]["description"]
    assert main["1463"]["name"] == "Externer Außentemperaturfühler"
    assert main["1086"]["name"] == "Timer-Stummschaltung aktivieren"
    assert "0x243E" in main["1086"]["description"]
    assert main["1437"]["name"] == "Gehäusewannenheizung Nachlauf nach dem Abtauen"
    assert main["1136"]["name"] == "Mischventil Regel-I"
    assert "DIGI5" in main["1136"]["notes"]


def test_reverse_engineered_temperature_sources_and_diagnostics():
    main, _display = _load_static_maps()

    for register in (1049, 1231, 1464):
        assert main[str(register)]["temperature_source"] == "effective_at"

    for register in (*range(1167, 1173), 1229, 1230, 1233, 1356, 1437):
        assert main[str(register)]["temperature_source"] == "local_t04"

    assert main["1464"]["name"] == "AT-Grenzwert Heiz-/Sommerabschaltung"
    assert main["1464"]["hysteresis"] == "-3.0 K"
    assert main["1465"]["name"] == "Verzögerungszeit Heiz-/Sommerabschaltung"
    assert "1465 × 120 Scheduler-Ticks" in main["1465"]["description"]

    assert main["1561"]["mode"] == "read"
    assert main["1561"]["type"] == "MINUTES"
    assert "A34 - elapsed/120" in main["1561"]["description"]
    assert main["1852"]["mode"] == "read"
    assert main["1852"]["type"] == "RPM"
    assert main["1852"]["unit"] == "rpm"

    external_sensor = main["2033"]
    assert external_sensor["type"] == "TEMP1"
    assert external_sensor["unit"] == "°C"
    assert "Analogkanal 23" in external_sensor["description"]
    assert "Klemme 3/4" in external_sensor["description"]
    assert "Fehlerwert ist keine Temperaturangabe" in external_sensor["description"]


def test_confirmed_humidity_and_defrost_parameter_metadata():
    main, _display = _load_static_maps()

    assert main["1388"]["name"] == "Taupunktabstand für den Kühlwassersollwert"
    assert main["1388"]["type"] == "TEMP1"
    assert main["1388"]["unit"] == "K"
    assert main["1388"]["default"] == "2.0 K"

    assert main["1389"]["name"] == "Raum-/Außentemperaturdifferenz für Kühlstopp"
    assert main["1389"]["type"] == "TEMP1"
    assert main["1389"]["temperature_source"] == "local_t04"
    assert "minus 1 K" in main["1389"]["description"]

    assert main["1402"]["block"] == "D"
    assert main["1402"]["code"] == "D100"
    assert main["1402"]["type"] == "MINUTES"
    assert main["1402"]["unit"] == "min"
    assert "fiktive" in main["1402"]["notes"]


def test_confirmed_flow_and_multizone_mapping_metadata():
    main, _display = _load_static_maps()

    assert main["1022"]["type"] == "FLOW_M3H_X100"
    assert main["1022"]["unit"] == "m³/h"
    assert "Q_eff = Q_base" in main["1022"]["description"]
    assert [main[str(reg)]["type"] for reg in (2160, 2161, 2162)] == ["TEMP1"] * 3
    assert main["2163"]["type"] == "PERCENT"
    assert "100 - RAW" in main["2163"]["description"]
    for reg in (2140, 2141, 2142, 2143):
        assert main[str(reg)]["type"] == "RAW"
        assert "physikalische Bedeutung ist weiterhin offen" in main[str(reg)]["description"]


def test_issue_register_mappings_and_diag_bitmaps():
    main, _display = _load_static_maps()

    assert main["2109"]["type"] == "BITFIELD"
    assert main["2146"]["type"] == "BITFIELD"
    assert main["2146"]["baseline"] == "0x002C"
    assert main["2146"]["baseline_v35"] == "0x022C"
    assert main["2146"]["practical_status_bits"] == [4, 6, 8]
    assert "Heiz-/Sommerabschaltung aktiv" in main["2146"]["bit_map"]["4"]
    assert "S10-Hardwaresteuerpfad aktiv" in main["2146"]["bit_map"]["6"]
    assert "60-s-Service-/Engineering-Qualifizierung" in main["2146"]["note"]
    assert "ENG:A:5036" in main["2146"]["bit_map"]["8"]
    assert "KI-Frequenzregelung" in main["2146"]["bit_map"]["9"]
    assert "V3.5 fest gesetzt" in main["2146"]["bit_map"]["9"]
    assert main["2147"]["type"] == "INT16"
    assert "HYD61:2050" in main["2147"]["note"]
    assert main["1349"]["write_min"] == 1
    assert main["1464"]["temperature_source"] == "effective_at"
    assert "Heiz-/Sommerabschaltung" in main["1464"]["name"]
    assert set(str(reg) for reg in range(6073, 6081)).issubset(main)
    assert all(main[str(reg)]["type"] == "BITFIELD" for reg in range(6073, 6081))
    assert main["6073"]["bit_map"]["2"] == "Vierwegeventil"
    assert set(main["6074"]["bit_map"]) == {"0", "1", "2", "3", "4", "8", "12"}
    assert main["6080"]["bit_map"]["5"] == "E035"

    keys = list(main)
    assert keys.index("2149") < keys.index("2151") < keys.index("2152")
    assert keys.index("2152") < keys.index("2155") < keys.index("2160")


def test_c14_write_minimum_is_loaded_and_validated():
    from core.foxair_phnix_core import RegisterMap, validate_register_write_value

    info = RegisterMap(str(MAIN_MAP_PATH)).get(1349)
    assert info.write_min == 1
    assert validate_register_write_value(1, info) == 1
    with pytest.raises(ValueError, match="mindestens 1"):
        validate_register_write_value(0, info)


def test_v35_remote_main_register_metadata():
    main, _display = _load_static_maps()

    gate = main["1540"]
    assert gate["mode"] == "r/w"
    assert gate["firmware"] == "V3.5+"
    assert gate["default"] == "0"
    assert gate["ui_visibility"] == "engineering"
    assert gate["value_map"] == {"0": "Aus", "1": "Ein"}
    assert "Warmlink" in gate["app_label"]

    assert "1557" not in main
    effective_target = main["2017"]
    assert effective_target["mode"] == "read"
    assert effective_target["type"] == "TEMP1"
    assert effective_target["firmware"] == "V3.5+"

    scaling = main["1492"]
    assert scaling["ui_visibility"] == "engineering"
    assert "rangeStart" not in scaling and "rangeEnd" not in scaling
    assert main["1430"]["ui_visibility"] == "engineering"
    assert "firmware" not in main["1430"]


def test_v35_warmlink_service_registers_stay_separate_from_main_map():
    from cloud.warmlink_codes import (
        WARMLINK_SERVICE_REGISTERS,
        WARMLINK_SERVICE_SLAVE,
    )

    main, _display = _load_static_maps()
    assert WARMLINK_SERVICE_SLAVE == 0x63
    assert set(range(8021, 8029)).issubset(WARMLINK_SERVICE_REGISTERS)
    assert set(range(8021, 8029)).isdisjoint(_numeric_keys(main))

    for register in range(8021, 8024):
        item = WARMLINK_SERVICE_REGISTERS[register]
        assert "Cap" in item["name"]
        assert item["ttl_minutes"] == 20
        assert item["effect"].startswith("effective_reference = min(")

    assert WARMLINK_SERVICE_REGISTERS[8021]["operating_mode"] == "Cooling"
    assert WARMLINK_SERVICE_REGISTERS[8022]["operating_mode"] == "Heating"
    assert WARMLINK_SERVICE_REGISTERS[8023]["operating_mode"] == "DHW"

    assert "R03 - value" in WARMLINK_SERVICE_REGISTERS[8024]["effect"]
    assert "R02 + value" in WARMLINK_SERVICE_REGISTERS[8025]["effect"]
    assert "R01 + value" in WARMLINK_SERVICE_REGISTERS[8026]["effect"]
    for register in range(8024, 8029):
        assert WARMLINK_SERVICE_REGISTERS[register]["ttl_minutes"] == 120
    for register in (8027, 8028):
        assert "Heating: target += offset" in WARMLINK_SERVICE_REGISTERS[register]["effect"]
        assert "Cooling: target -= offset" in WARMLINK_SERVICE_REGISTERS[register]["effect"]

    boost = WARMLINK_SERVICE_REGISTERS[8055]
    assert "engineering" in boost["mode"]
    assert boost["write_allowed"] is False
    assert "ttl_minutes" not in boost
    assert "RAM-only" in boost["persistence"]


def test_every_normal_register_write_uses_central_validation():
    source = (ROOT / "foxair_phnix_control.py").read_text(encoding="utf-8")
    after_send_write = source.split("    def send_register_write(", 1)[1]
    send_write = after_send_write.split("\n    def ", 1)[0]
    direct_write = after_send_write.split("    def send_write_frame(", 1)[1].split("\n    def ", 1)[0]
    timer_write = source.split("    def send_timer_values(", 1)[1].split("\n    def ", 1)[0]

    validation = "validate_register_write_value(int(value), info)"
    assert validation in send_write
    assert send_write.index(validation) < send_write.index("_send_validated_register_write")
    assert "self.send_register_write(addr, value" in direct_write
    assert ".enqueue_write(" not in direct_write
    assert "validate_register_write_value(int(value), self.regmap.get(int(addr)))" in timer_write


def test_sg_ready_editor_handles_direct_only_8801():
    source = (ROOT / "dialogs" / "sg_ready_editor_dialog.py").read_text(encoding="utf-8")
    logic = (ROOT / "core" / "sg_ready.py").read_text(encoding="utf-8")
    docs = (ROOT / "docs" / "sg_ready.md").read_text(encoding="utf-8")

    assert "READ_LABEL_VIRTUAL = \"SG virtueller Eingang 8801\"" in source
    assert "SG_MODE_OPTIONS" in source
    assert "uses_virtual_sg_input" in source
    assert "Virtueller SG-Modus (8801, nur direkt)" in source
    assert 'int(sg_mode) in (3, 7)' in logic
    assert 'str(backend_key) == "standard_modbus"' in logic
    assert "Low PV – Begrenzung über SG03 (1336)" in logic
    assert "Neutral / Normalbetrieb – keine SG-Anpassung" in logic
    assert "High PV – SG05/SG06 Anhebung, SG07 Absenkung" in logic
    assert "`5/6/7`" in docs
    assert "AI Saving / Remote Energy Control" in docs
    assert "Low PV / Neutral / High PV" in docs
    assert "10-minütige Umschaltsperre" in docs
    assert "zunächst auf `0` und anschließend wieder auf `3`" in docs



def test_warmlink_cloud_confirmed_mappings_follow_current_local_codes():
    from cloud.warmlink_codes import (
        ALL_WARMLINK_CLOUD_CODES,
        WARMLINK_CLOUD_CODE_HINTS,
        WARMLINK_GL9_TESTED_UNSUPPORTED_CODES,
    )

    main, _display = _load_static_maps()

    by_code = {}
    for register, metadata in main.items():
        if not isinstance(metadata, dict):
            continue
        local_code = str(metadata.get("code") or "").strip()
        if local_code:
            by_code.setdefault(local_code, []).append(int(register))

    # A confirmed local_code is the stable identity. Stored register numbers
    # must follow the current register map instead of historical addresses.
    for cloud_code, hint in WARMLINK_CLOUD_CODE_HINTS.items():
        if str(hint.get("confidence") or "").lower() != "confirmed":
            continue
        local_code = str(hint.get("local_code") or "").strip()
        matches = by_code.get(local_code, [])
        if len(matches) == 1:
            assert int(hint["modbus_register"]) == matches[0], (
                f"{cloud_code}: stale Cloud mapping for {local_code}"
            )

    expected_live_aliases = {
        "Power": 1011,
        "Mode": 1012,
        "E17": 1147,
        "1206": 1206,
        "1208": 1208,
        "compensate_slope": 1234,
        "compensate_offset": 1235,
        "O15": 2020,
        "O17": 2022,
        "InputCurrent1": 2029,
        "2029": 2029,
        "2030": 2030,
        "2031": 2031,
        "T35": 2057,
        "code_version": 2104,
        "MainBoard Version": 2105,
    }
    for cloud_code, register in expected_live_aliases.items():
        hint = WARMLINK_CLOUD_CODE_HINTS[cloud_code]
        assert hint["confidence"] == "confirmed"
        assert int(hint["modbus_register"]) == register

    for code in ("InputCurrent1", "2029", "2030", "2031"):
        assert code in ALL_WARMLINK_CLOUD_CODES

    assert {"Manual-mute", "State_power", "State_mode", "Set_Temp"}.issubset(
        set(WARMLINK_GL9_TESTED_UNSUPPORTED_CODES)
    )

    assert WARMLINK_CLOUD_CODE_HINTS["Z21"]["confidence"] == "unknown"
    assert WARMLINK_CLOUD_CODE_HINTS["H45"]["confidence"] == "unknown"
