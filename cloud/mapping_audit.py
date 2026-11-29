"""Read-only catalog audit; runtime support requires actual scan rows."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re

from cloud.register_resolver import (
    current_register_definitions, resolve_cloud_field, resolve_cloud_projection_register, resolve_cloud_register,
)
from cloud.warmlink_codes import (
    WARMLINK_644_DISCOVERY_CODES, WARMLINK_CLOUD_CODE_HINTS, merged_cloud_metadata,
)


def audit_cloud_mappings(rows=None, *, hints=None, register_defs=None, discovery_codes=None):
    """Compare discovery, reviewed hints and current MAIN definitions.

    ``rows`` optionally supplies normalized rows from one current scan. Static
    app knowledge or a historical GL9 test never asserts runtime support.
    Confirmed mapping errors fail the audit; unmapped codes and aliases are
    reported separately and never acquire a guessed register.
    """
    hints = WARMLINK_CLOUD_CODE_HINTS if hints is None else hints
    definitions = current_register_definitions() if register_defs is None else register_defs
    discovery = set(WARMLINK_644_DISCOVERY_CODES if discovery_codes is None else discovery_codes)
    if rows is not None:
        rows = tuple(rows)
    live = {str(row["code"]): row for row in rows or [] if row.get("code")}
    codes = sorted(discovery | set(hints) | set(live))
    entries, errors, aliases = [], [], defaultdict(list)
    for code in codes:
        hint = hints.get(code, {})
        strict = resolve_cloud_register(code, hint, definitions)
        projection = resolve_cloud_projection_register(code, hint, definitions)
        declared = hint.get("modbus_register")
        confirmed = str(hint.get("confidence", "")).lower() == "confirmed"
        field = resolve_cloud_field(code, hint, definitions)
        if hint.get("field_register") and not field:
            errors.append({"code": code, "error": "field_mapping_unresolved"})
        if confirmed and declared is not None:
            if str(declared) not in definitions:
                errors.append({"code": code, "error": "target_missing", "register": declared})
            if strict is None:
                errors.append({"code": code, "error": "confirmed_mapping_unresolved"})
            elif strict != declared:
                errors.append({"code": code, "error": "hint_target_mismatch",
                               "hint_register": declared, "resolved_register": strict})
            if projection != strict:
                errors.append({"code": code, "error": "projection_resolver_mismatch"})
        if strict is not None:
            aliases[strict].append(code)
        row = live.get(code, {})
        supported = row.get("supported") if isinstance(row.get("supported"), bool) else None
        deliberate = bool(hint.get("mapping_intentionally_absent"))
        entries.append({
            "code": code, "known": code in discovery or code in hints,
            "discovery": code in discovery,
            "app_known": bool(merged_cloud_metadata(code).get("app_known")),
            "hint_known": bool(hint), "supported": supported,
            "gl9_tested_supported": hint.get("gl9_tested_supported"),
            "confirmed_mapped": strict is not None and confirmed,
            "derived_mapped": strict is not None and hint.get("confidence") == "derived", "main_register": strict,
            "projection_register": projection,
            "field_register": hint.get("field_register") if field else None,
            "byte_field": hint.get("byte_field") if field else None,
            "bit": hint.get("bit") if field else None,
            "mapping_intentionally_absent": deliberate,
            "mapping_missing": strict is None and not field and not deliberate,
        })
    return {
        "counts": {
            "known": sum(entry["known"] for entry in entries),
            "app_known": sum(entry["app_known"] for entry in entries),
            "discovery": len(discovery),
            "confirmed_mapped": sum(entry["confirmed_mapped"] for entry in entries),
            "derived_mapped": sum(entry["derived_mapped"] for entry in entries),
            "confirmed_fields": sum(entry["field_register"] is not None for entry in entries),
            "confirmed_main_registers": len({entry["main_register"] for entry in entries if entry["confirmed_mapped"]}),
            "mapping_missing": sum(entry["mapping_missing"] for entry in entries),
            "mapping_intentionally_absent": sum(entry["mapping_intentionally_absent"] for entry in entries),
            "supported": None if rows is None else sum(entry["supported"] is True for entry in entries),
            "supported_unmapped": None if rows is None else sum(
                entry["supported"] is True and not (
                    entry["confirmed_mapped"] or entry["derived_mapped"] or entry["field_register"] is not None
                ) for entry in entries),
        },
        "errors": errors,
        "metadata_differences": audit_cloud_metadata(rows or (), hints, definitions),
        "aliases": [{"main_register": register, "codes": values}
                    for register, values in sorted(aliases.items()) if len(values) > 1],
        "codes": entries,
    }


def _address(value):
    match = re.fullmatch(r"(\d+)(?:[_-]([LH]))?", str(value).strip(), flags=re.I)
    if match:
        return int(match[1]), {"L": "low", "H": "high"}.get((match[2] or "").upper())
    return None


def audit_cloud_metadata(rows, hints, definitions):
    """Compare explicit observations, preserving distinct address/code pairs.

    Input is decoded metadata only. Missing fields and free-form labels are
    evidence gaps. Bit order is taken only from explicit bit positions.
    """
    results = []
    for row in rows:
        code = str(row.get("code") or row.get("num") or "").strip()
        if not code:
            continue
        hint = hints.get(code, {})
        register = resolve_cloud_register(code, hint, definitions)
        expected_addr = hint.get("field_register") or hint.get("reported_address") or register
        definition = definitions.get(str(register), {}) or resolve_cloud_field(code, hint, definitions)
        expected = {
            "address": (expected_addr, hint.get("byte_field")) if expected_addr is not None else None,
            "dataType": hint.get("cloud_dataType") or hint.get("dataType"),
            "rangeStart": hint.get("rangeStart"),
            "rangeEnd": hint.get("rangeEnd"),
            "unit": definition.get("unit") or hint.get("unit"),
            "step": definition.get("step"),
            "enum": definition.get("value_map") if definition.get("type") == "ENUM" else None,
            "bitaryList": definition.get("bit_map"),
        }
        observed = {key: row.get(key) for key in expected}
        observed["address"] = _address(observed["address"])
        observed["dataType"] = observed["dataType"] or row.get("dataTypeAi")
        fields = {}
        for key, value in observed.items():
            reference = expected[key]
            if value in (None, "", [], {}) or reference is None:
                fields[key] = "unverified"
                continue
            if key in {"rangeStart", "rangeEnd", "step"}:
                try:
                    value, reference = Decimal(str(value)), Decimal(str(reference))
                except InvalidOperation:
                    fields[key] = "unverified"
                    continue
            if key in {"enum", "bitaryList"}:
                if not isinstance(value, dict):
                    fields[key] = "unverified"
                    continue
                value, reference = {str(k) for k in value}, {str(k) for k in reference}
            fields[key] = "match" if value == reference else "differs"
        # Signedness and scaling belong to the local wire word. Cloud returns
        # engineering values. Record absent evidence instead of equating them.
        fields.update(signedness="unverified", scale="unverified")
        results.append({"code": code, "address": observed["address"], "fields": fields})
    return results
