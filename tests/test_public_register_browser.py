"""Check that the public register export retains the V3.5 field metadata."""
import json

import build_register_browser as browser


def test_public_register_browser_preserves_packed_fields_and_diagnostics(tmp_path, monkeypatch):
    output = tmp_path / "registers.json"
    monkeypatch.setattr(browser, "OUT", output)
    browser.main()
    rows = {
        row["id"]: row
        for row in json.loads(output.read_text(encoding="utf-8"))["registers"]
        if row["category"] == "main"
    }
    for reg, codes in {
        1467: ("Z23", "Z24"),
        1481: ("P18", "Z25"),
        1486: ("A46", "A47"),
        1492: ("H54", "R85"),
    }.items():
        row = rows[reg]
        assert row["access"] == "Teilfelder schreibbar"
        assert row["write_backends"] == ["standard_modbus"]
        assert tuple(row["byte_fields"][p]["code"] for p in ("low", "high")) == codes
        assert all(row["byte_fields"][p]["write_allowed"] for p in ("low", "high"))
    assert rows[1492]["byte_fields"]["high"]["write_max"] == 100
    assert rows[2160]["availability"]["ambiguous_zero"] is True
    assert rows[2179]["availability"]["engineering_bounds"] == [0, 100]
    assert 14 in rows[2034]["contact_unknown_polarity_bits"]
    assert rows[2034]["access"] == "Nur lesen"
    assert rows[1050]["knowledge"]["effective_min"]["value"] == 10
    assert all(rows[register]["unit"] == "K" and rows[register]["access"] == "Lesen / Schreiben"
               for register in (1160, 1161, 1174, 1175))
    assert rows[2013]["name"] == "Wirksamer Regelsollwert"
    assert rows[2017]["name"] == "Berechneter Heizwassersollwert"
    assert "write_min" not in rows[1050]
    assert rows[6020]["access"] == "Nur lesen"
    assert rows[6020]["interface"] == "direct_user_modbus"
    assert rows[6020]["availability"]["invalid_raw"] == [32767]
    assert rows[1016]["cloud_code"] == "hanControl"
    assert rows[1016]["cloud_silent_bit_write"] == 1
    assert set(rows[1016]["bit_map"]) == {"0", "1", "2"}

    for address, label in ((2157, "PV_Power"), (2158, "NaturalGasPrice")):
        row = rows[address]
        assert row["app_label"] == label
        assert row["type"] == "RAW" and row["access"] == "Nur lesen"
        assert "unit" not in row and "code" not in row
    assert "KI-Frequenzregelung" in rows[2146]["bit_map"]["9"]
    assert "Standard" in rows[2133]["value_map"]["5"]
    for address in (2115, 2116):
        assert rows[address]["unit"] == "%" and rows[address]["access"] == "Nur lesen"


def test_whole_word_access_is_not_inferred_from_read_only_fields():
    assert browser.access({"mode": "r/w", "byte_fields": {"low": {"write_allowed": False}}}) == "Nur lesen"


def test_public_register_browser_preserves_local_display_codes_separately(tmp_path, monkeypatch):
    output = tmp_path / "registers.json"
    monkeypatch.setattr(browser, "OUT", output)
    browser.main()
    rows = {
        row["id"]: row
        for row in json.loads(output.read_text(encoding="utf-8"))["registers"]
        if row["category"] == "main"
    }
    source = browser.load("foxair_phnix_registers.json")
    aliases = {
        int(reg): entry for reg, entry in source.items()
        if reg.isdecimal() and entry.get("display_code") and not entry.get("virtual")
    }
    assert aliases[1212]["display_code"] == "R200"
    assert aliases[1022]["display_code"] == "P200"
    assert aliases[2060]["display_code"] == "T200"
    for reg, entry in aliases.items():
        assert rows[reg]["display_code"] == entry["display_code"]
        assert rows[reg].get("code") == (entry.get("code") or None)
    assert rows[1212].get("code") is None
    assert rows[2060]["code"] == "2060"
