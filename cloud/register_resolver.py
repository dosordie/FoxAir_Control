"""Authoritative WarmLink cloud-code to current local-register resolution."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Any, Mapping

from cloud.mapping_validation import register_code_from_definition
from cloud.operating_timer import M_CODE_REGISTERS


# Confirmed cloud aliases whose target has no suitable ``code`` field in the
# local register map.  Keep this deliberately explicit: spelling alone must
# never turn an unknown/candidate cloud code into a mapping.
CONFIRMED_REGISTER_ALIASES: dict[str, int] = {
    "hanControl": 1016,
    "2014": 2014,
    "Zone 1 Room Temp": 2160,
    "Zone 2 Mixing Temp": 2161,
    "Zone 2 Room Temp": 2162,
    "Zone 2 Mixing Valve": 2163,
    "2146": 2146,
    "2115": 2115,
    "2116": 2116,
    "Power": 1011,
    "Mode": 1012,
    "ModeState": 2012,
    "O01~023": 2019,
    "O15": 2020,
    "O17": 2022,
    "S01~S10": 2034,
    "Timer_Mute_On_En": 1244,
    "TimerMuteOnHour": 1245,
    "TimerMuteOnMinute": 1246,
    "Timer_Mute_Off_En": 1247,
    "TimerMuteOffHour": 1248,
    "TimerMuteOffMinute": 1249,
    "compensate_slope": 1234,
    "compensate_offset": 1235,
    "code_version": 2104,
    "MainBoard Version": 2105,
    "Fault1": 2081,
    "Fault2": 2082,
    "Fault3": 2083,
    "Fault4": 2084,
    "Fault5": 2085,
    "Fault6": 2086,
    "Fault7": 2087,
    "Fault8": 2088,
    "Fault9": 2089,
    "Fault10": 2090,
    "CP1-1": 1250,
    "CP1-2": 1251,
    "CP1-3": 1252,
    "CP1-5": 1253,
    "CP1-6": 1254,
    "CP1-7": 1255,
    "1250": 1250,
    "T57": 2023,
}


@lru_cache(maxsize=1)
def current_register_definitions() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[1] / "data" / "foxair_phnix_registers.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


@lru_cache(maxsize=1)
def _current_register_code_index():
    index = {}
    for reg_text, definition in current_register_definitions().items():
        code = register_code_from_definition(definition).upper()
        if code:
            try:
                index.setdefault(code, []).append(int(reg_text))
            except (TypeError, ValueError):
                pass
    return index


def resolve_cloud_register(
    cloud_code: str,
    hint: Mapping[str, Any],
    register_defs: Mapping[str, Any] | None = None,
) -> int | None:
    """Resolve reviewed routing against the *current* register map.

    M-timer routes are explicitly authorized schema derivations; their
    confidence remains derived until the direct Modbus comparison.

    A unique ``local_code`` match takes precedence over the historical address
    stored in the hint.  Only reviewed aliases may bypass that code lookup.
    """
    code = str(cloud_code or "").strip()
    if str(hint.get("confidence") or "").strip().lower() != "confirmed":
        # Explicitly authorized M schema routing is derived, not Modbus-live verified.
        reg = M_CODE_REGISTERS.get(code)
        definitions = register_defs if register_defs is not None else current_register_definitions()
        if (reg is not None and hint.get("confidence") == "derived"
                and hint.get("modbus_register") == reg and str(reg) in definitions):
            return reg
        return None
    definitions = register_defs if register_defs is not None else current_register_definitions()
    local_code = str(hint.get("local_code") or "").strip().upper()
    if local_code:
        if register_defs is None:
            matches = _current_register_code_index().get(local_code, [])
        else:
            matches = []
            for reg_text, definition in definitions.items():
                if register_code_from_definition(definition).upper() != local_code:
                    continue
                try:
                    matches.append(int(reg_text))
                except (TypeError, ValueError):
                    continue
        if len(matches) == 1:
            return matches[0]
    alias = CONFIRMED_REGISTER_ALIASES.get(code)
    if alias is not None and str(alias) in definitions:
        return alias
    return None


def resolve_cloud_projection_register(
    cloud_code: str,
    hint: Mapping[str, Any],
    register_defs: Mapping[str, Any] | None = None,
) -> int | None:
    """Resolve read-only projections without promoting their Modbus confidence."""
    confirmed = resolve_cloud_register(cloud_code, hint, register_defs)
    if confirmed is not None:
        return confirmed
    if not bool(hint.get("cloud_projection_allowed")):
        return None
    if bool(hint.get("write_allowed")):
        return None
    try:
        reg = int(hint.get("modbus_register"))
    except (TypeError, ValueError):
        return None
    definitions = register_defs if register_defs is not None else current_register_definitions()
    return reg if str(reg) in definitions else None


def resolve_cloud_field(code: str, hint: Mapping[str, Any], definitions=None) -> Mapping[str, Any]:
    """Resolve one Cloud scalar inside a MAIN word without projecting a whole word."""
    definitions = current_register_definitions() if definitions is None else definitions
    definition = definitions.get(str(hint.get("field_register")), {})
    if position := hint.get("byte_field"):
        field = definition.get("byte_fields", {}).get(position, {})
        return field if field.get("code") == code else {}
    if (bit := hint.get("bit")) is not None:
        name = definition.get("bit_map", {}).get(str(bit))
        if name:
            return {"name": name, "type": "DIGI1"}
    return {}
