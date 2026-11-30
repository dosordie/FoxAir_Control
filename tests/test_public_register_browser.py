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


def test_whole_word_access_is_not_inferred_from_read_only_fields():
    assert browser.access({"mode": "r/w", "byte_fields": {"low": {"write_allowed": False}}}) == "Nur lesen"
