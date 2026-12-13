#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import os
import socket
import struct
import time
try:
    import serial  # type: ignore
except Exception:  # pyserial optional, nur fuer COM-Port Transport
    serial = None
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

from cloud.warmlink_codes import warmlink_service_metadata

DEFAULT_BUS_ADDR = 0x63
USER_DIAG_START = 6001
USER_DIAG_END = 6090
MODBUS_FUNC_READ_HOLDING = 0x03
MODBUS_FUNC_WRITE_SINGLE = 0x06
MODBUS_FUNC_WRITE_MULTIPLE = 0x10
SUPPORTED_FUNCTIONS = {MODBUS_FUNC_READ_HOLDING, MODBUS_FUNC_WRITE_SINGLE, MODBUS_FUNC_WRITE_MULTIPLE}
INCOMPLETE = object()
IAC = 0xFF

# bekannte Warmlink/WP-Blockframes. Struktur ist im Kern Modbus-FC16:
# addr 10 start qty byte_count data crc
# Bei den grossen Paketen ist qty=90 und byte_count=0xB4.
WORD_LEN_TYPES = {
    0x03E9,  # 1001 (neuere Display-FW)
    0x0443,  # 1091 (neuere Display-FW)
    0x049D,  # 1181 (neuere Display-FW)
    0x03FA,  # 1018 (Legacy V1.3 Paket 1)
    0x044D,  # 1101 (Legacy V1.3 Paket 2)
    0x04A7,  # 1191 (Legacy V1.3 Paket 3)
    0x04F7,  # 1271
    0x0551,  # 1361
    0x05AB,  # 1451 (neuere Display-FW)
    0x0605,  # 1541 (neuere Display-FW)
    0x05B5,  # 1461/Legacy optionaler Testblock V1.3
    0x060F,  # 1551/Legacy optionaler Testblock V1.3
    0x07D1,  # 2001
    0x082B,  # 2091
}

def s16(value: int) -> int:
    return value - 0x10000 if value & 0x8000 else value


def hexdump(data: bytes, max_len: int = 128) -> str:
    if max_len == -1:
        max_len = len(data)
    out = data[:max_len].hex(" ")
    if len(data) > max_len:
        out += f" ... (+{len(data) - max_len}B)"
    return out


def ascii_preview(data: bytes, max_len: int = 128) -> str:
    if max_len == -1:
        max_len = len(data)
    chunk = data[:max_len]
    out = "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)
    if len(data) > max_len:
        out += f"...(+{len(data) - max_len}B)"
    return out


def hex_ascii_line(data: bytes, max_len: int = -1) -> str:
    return f"{hexdump(data, max_len)}    |{ascii_preview(data, max_len)}|"


def u16be_words(data: bytes) -> List[int]:
    cut = len(data) - (len(data) % 2)
    if cut <= 0:
        return []
    return list(struct.unpack(">" + "H" * (cut // 2), data[:cut]))


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def crc_bytes_le(data_without_crc: bytes) -> bytes:
    return crc16_modbus(data_without_crc).to_bytes(2, "little")


def crc_check_frame(raw: bytes) -> Tuple[bool, int, int]:
    if len(raw) < 4:
        return False, 0, 0
    got = int.from_bytes(raw[-2:], "little")
    calc = crc16_modbus(raw[:-2])
    return got == calc, got, calc


def build_write_frame(addr: int, value: int, slave_addr: int = DEFAULT_BUS_ADDR) -> bytes:
    if not 0 <= addr <= 0xFFFF:
        raise ValueError("Adresse außerhalb 0..65535")
    if not 0 <= value <= 0xFFFF:
        raise ValueError("Wert außerhalb 0..65535")
    if not is_possible_bus_addr(slave_addr):
        raise ValueError("Bus-Adresse außerhalb 1..247")

    frame_wo_crc = bytes([
        slave_addr, 0x10,
        (addr >> 8) & 0xFF, addr & 0xFF,
        0x00, 0x01,
        0x02,
        (value >> 8) & 0xFF, value & 0xFF,
    ])
    return frame_wo_crc + crc_bytes_le(frame_wo_crc)



def build_write_single_frame(addr: int, value: int, slave_addr: int = DEFAULT_BUS_ADDR) -> bytes:
    """Standard Modbus FC06: Write Single Register."""
    if not 0 <= addr <= 0xFFFF:
        raise ValueError("Adresse außerhalb 0..65535")
    if not 0 <= value <= 0xFFFF:
        raise ValueError("Wert außerhalb 0..65535")
    if not is_possible_bus_addr(slave_addr):
        raise ValueError("Bus-Adresse außerhalb 1..247")

    frame_wo_crc = bytes([
        slave_addr, 0x06,
        (addr >> 8) & 0xFF, addr & 0xFF,
        (value >> 8) & 0xFF, value & 0xFF,
    ])
    return frame_wo_crc + crc_bytes_le(frame_wo_crc)

def build_write_multiple_one_frame(addr: int, value: int, slave_addr: int = DEFAULT_BUS_ADDR) -> bytes:
    """Alias fuer bisherigen Warmlink/FC16 Einzelregister-Write."""
    return build_write_frame(addr, value, slave_addr=slave_addr)



def build_write_registers_frame(addr: int, values: list[int] | tuple[int, ...], slave_addr: int = DEFAULT_BUS_ADDR) -> bytes:
    """Modbus FC16: Write Multiple Registers fuer echte Mehrwort-Bloecke.

    Wird fuer Display/DWIN-Paketbloecke genutzt, z.B. Unit 3, Start 1001, Qty 90.
    """
    if not 0 <= addr <= 0xFFFF:
        raise ValueError("Adresse außerhalb 0..65535")
    if not is_possible_bus_addr(slave_addr):
        raise ValueError("Bus-Adresse außerhalb 1..247")
    vals = [int(v) & 0xFFFF for v in values]
    if not 1 <= len(vals) <= 123:
        raise ValueError("Registeranzahl für FC16 außerhalb 1..123")
    end_addr = addr + len(vals) - 1
    if end_addr > 0xFFFF:
        raise ValueError("Adresse+Anzahl außerhalb 0..65535")
    byte_count = len(vals) * 2
    payload = bytearray([
        slave_addr, 0x10,
        (addr >> 8) & 0xFF, addr & 0xFF,
        (len(vals) >> 8) & 0xFF, len(vals) & 0xFF,
        byte_count & 0xFF,
    ])
    for value in vals:
        payload.append((value >> 8) & 0xFF)
        payload.append(value & 0xFF)
    frame_wo_crc = bytes(payload)
    return frame_wo_crc + crc_bytes_le(frame_wo_crc)


def build_read_frame(addr: int, quantity: int = 1, slave_addr: int = DEFAULT_BUS_ADDR) -> bytes:
    if not 0 <= addr <= 0xFFFF:
        raise ValueError("Adresse außerhalb 0..65535")
    if not 1 <= quantity <= 125:
        raise ValueError("Anzahl außerhalb 1..125")
    if not is_possible_bus_addr(slave_addr):
        raise ValueError("Bus-Adresse außerhalb 1..247")

    frame_wo_crc = bytes([
        slave_addr, 0x03,
        (addr >> 8) & 0xFF, addr & 0xFF,
        (quantity >> 8) & 0xFF, quantity & 0xFF,
    ])
    return frame_wo_crc + crc_bytes_le(frame_wo_crc)

@dataclass
class RegisterInfo:
    name: str = ""
    dtype: str = "RAW"
    value_map: Optional[Dict[int, str]] = None
    bit_map: Optional[Dict[int, str]] = None
    write_min: Optional[int] = None
    bitfield_compact: bool = False
    bit_descriptions: Optional[Dict[int, str]] = None
    metadata: Optional[Dict[str, Any]] = None


def validate_register_write_value(value: int, info: RegisterInfo) -> int:
    """Validate a raw write value against safety limits from the mapping."""
    raw_value = int(value)
    metadata = info.metadata or {}
    if metadata.get("write_allowed") is False:
        raise ValueError("Register ist nur lesbar.")
    if metadata.get("byte_fields"):
        raise ValueError("Gepacktes Register: ein einzelnes Bytefeld im Registerdialog auswählen.")
    return _validate_write_constraints(raw_value, metadata, info.write_min)


def _validate_write_constraints(raw_value: int, metadata: Mapping[str, Any], minimum: int | None) -> int:
    maximum = metadata.get("write_max")
    choices = metadata.get("value_map", {}) if metadata.get("write_enum") else None
    if (minimum is not None or maximum is not None or choices is not None) and not -32768 <= raw_value <= 65535:
        raise ValueError("Schreibwert liegt außerhalb des 16-Bit-Bereichs.")
    signed_value = s16(raw_value & 0xFFFF)
    if minimum is not None and signed_value < int(minimum):
        raise ValueError(f"Schreibwert muss mindestens {minimum} sein")
    if maximum is not None and signed_value > int(maximum):
        raise ValueError(f"Schreibwert darf höchstens {maximum} sein")
    if choices is not None and str(signed_value) not in choices:
        raise ValueError("Schreibwert ist keine unterstützte Auswahl.")
    return raw_value


BYTE_SHIFTS = {"low": 0, "high": 8}


def replace_word_byte(word: int, position: str, byte: int) -> int:
    shift = BYTE_SHIFTS[position]
    return (word & (0xFFFF ^ (0xFF << shift))) | (byte << shift)


def validate_byte_field(info: RegisterInfo, position: str, byte: int) -> int:
    fields = (info.metadata or {}).get("byte_fields", {})
    field = fields.get(position) if position in BYTE_SHIFTS else None
    if not field or field.get("write_allowed") is not True:
        raise ValueError("Bytefeld ist nur lesbar oder unbekannt.")
    if not 0 <= byte <= 255:
        raise ValueError("Bytewert liegt außerhalb von 0 bis 255.")
    return _validate_write_constraints(byte, field, field.get("write_min"))


def update_register_byte(info: RegisterInfo, word: int, position: str, byte: int) -> int:
    if word is None or not 0 <= word <= 0xFFFF:
        raise ValueError("Aktuelles Registerwort fehlt oder ist ungültig.")
    return replace_word_byte(word, position, validate_byte_field(info, position, byte))


def unavailable_register_value(
    metadata: Mapping[str, Any], value, context: Mapping[int, int | float] | None = None, *, engineering=False,
) -> str:
    """Interpret diagnostics only with the context from their own transport."""
    if value is None:
        return "Nicht verfügbar"
    rules = metadata.get("availability", {})
    if not engineering and value in rules.get("invalid_raw", ()):
        return "Nicht verfügbar"
    context = context or {}
    for address, allowed in rules.get("requires", {}).items():
        other = context.get(int(address))
        if (other is not None and other not in allowed) or (other is None and rules.get("require_context")):
            return "Nicht verfügbar (Konfiguration)"
    for address, mask in rules.get("fault_bits", {}).items():
        other = context.get(int(address))
        if other is not None and int(other) & mask:
            return "Nicht verfügbar (Sensor/Kommunikation)"
    for address, minimum in rules.get("engineering_baseline_min", {}).items():
        other = context.get(int(address))
        if other is not None and (other if engineering else s16(int(other)) / 10) < minimum:
            return "Nicht verfügbar (Feuchtewert)"
    if bounds := rules.get("engineering_bounds"):
        physical = value if engineering else numeric_value_by_type(value, metadata.get("type", "RAW"))
        if not bounds[0] <= physical <= bounds[1]:
            return "Ungültiger Messwert"
    if rules.get("ambiguous_zero") and value == 0:
        return "Nicht verfügbar (Rohwert 0 mehrdeutig)"
    return ""


def format_register_value(raw_value: int | None, info: RegisterInfo, context=None, *, unit=None) -> str:
    metadata = info.metadata or {}
    if reason := unavailable_register_value(metadata, raw_value, context):
        return reason
    if fields := metadata.get("byte_fields"):
        parts = []
        for position, field in fields.items():
            value = (raw_value >> BYTE_SHIFTS[position]) & 0xFF
            choices = {int(key): label for key, label in field.get("value_map", {}).items()}
            if value and field.get("nonzero_label"):
                choices.setdefault(value, field["nonzero_label"])
            text = format_value_by_type(value, field["type"], choices, unit=field.get("unit"))
            parts.append(f"{field['code']} {text}")
        return " | ".join(parts)
    if metadata.get("cloud_local_unit") and info.dtype == "RAW":
        display = f"0x{raw_value & 0xFFFF:04X}"
    else:
        display = format_value_by_type(raw_value, info.dtype, info.value_map, info.bit_map,
                                       unit=unit or metadata.get("unit"), compact=info.bitfield_compact)
    qualifier = metadata.get("availability", {}).get("conditional_label")
    return f"{display} ({qualifier})" if qualifier else display


@dataclass
class DecodedRegister:
    slave_addr: int
    reg: int
    index: int
    frame_type: int
    raw_value: int
    signed_value: int
    display_value: str
    name: str
    dtype: str
    timestamp: float
    value_source: str = "modbus"
    cloud_value: Any = None

    @property
    def local_raw_value(self) -> int | None:
        """A cloud projection's legacy numeric carrier is not a local raw word."""
        return self.raw_value if self.value_source == "modbus" else None


@dataclass
class DecodedFrame:
    slave_addr: int
    func: int
    typ: int
    length_field: int
    payload: bytes
    trailer: bytes
    raw: bytes
    mode: str
    registers: List[DecodedRegister]
    crc_ok: bool
    crc_got: int
    crc_calc: int
    transaction_id: int | None = None
    request_context: object = None


class RegisterMap:
    def __init__(self, path: str):
        self.path = path
        self.items: Dict[int, RegisterInfo] = {}
        self.load(path)

    def load(self, path: str):
        self.items = {}
        if not path or not os.path.exists(path):
            return
        with open(path, "r", encoding="utf-8") as f:
            raw: Dict[str, Any] = json.load(f)
        for key, value in raw.items():
            try:
                reg = int(key, 0)
            except (TypeError, ValueError) as exc:
                key_text = str(key)
                if key_text in {"_comment", "_meta", "_source"} or key_text.startswith("_"):
                    # Allow JSON-safe metadata/comment keys in mapping files without
                    # exposing them as registers or breaking standard JSON parsing.
                    continue
                raise ValueError(f"Invalid register map key {key_text!r} in {path}") from exc
            if isinstance(value, list) and len(value) >= 2:
                self.items[reg] = RegisterInfo(str(value[0]), str(value[1]), None, None)
            elif isinstance(value, dict):
                
                raw_map = value.get("value_map") or value.get("values") or None
                value_map = None
                if isinstance(raw_map, dict):
                    value_map = {}
                    for mk, mv in raw_map.items():
                        try:
                            mi = int(mk, 0) if isinstance(mk, str) else int(mk)
                            value_map[mi] = str(mv)
                        except Exception:
                            pass
                raw_bit_map = value.get("bit_map") or value.get("bits") or None
                bit_map = None
                if isinstance(raw_bit_map, dict):
                    bit_map = {}
                    for mk, mv in raw_bit_map.items():
                        try:
                            mi = int(mk, 0) if isinstance(mk, str) else int(mk)
                            bit_map[mi] = str(mv)
                        except Exception:
                            pass
                write_min = value.get("write_min")
                self.items[reg] = RegisterInfo(
                    str(value.get("name", "")),
                    str(value.get("type", "RAW")),
                    value_map,
                    bit_map,
                    int(write_min) if write_min is not None else None,
                    bool(value.get("bitfield_compact", False)),
                    {int(k): str(v) for k, v in value.get("bit_descriptions", {}).items()},
                    dict(value),
                )
            else:
                self.items[reg] = RegisterInfo(str(value), "RAW")

    def get(self, reg: int) -> RegisterInfo:
        return self.items.get(reg, RegisterInfo())

    def __len__(self) -> int:
        return len(self.items)


def _decode_hhmm_value(raw_value: int) -> str:
    hour = (raw_value >> 8) & 0xFF
    minute = raw_value & 0xFF
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return f"ungültig {raw_value} / 0x{raw_value:04X}"


def _decode_timer_bit_byte(byte_value: int) -> str:
    days = []
    for name, bit in (("Mo", 1), ("Di", 2), ("Mi", 4), ("Do", 8), ("Fr", 16), ("Sa", 32), ("So", 64)):
        if byte_value & bit:
            days.append(name)
    state = "aktiv" if byte_value & 0x80 else "inaktiv"
    day_text = "+".join(days) if days else "keine Tage"
    return f"{state}, {day_text}"



def bitfield_states(raw_value: Optional[int], bit_map=None, bit_descriptions=None):
    """Shared 16-bit states for the formatter and diagnostic detail view."""
    labels, descriptions = bit_map or {}, bit_descriptions or {}
    return [
        (bit, labels.get(bit, f"B{bit} (unbekannt)"),
         descriptions.get(bit, labels.get(bit, "Bedeutung offen")),
         None if raw_value is None else bool(int(raw_value) & (1 << bit)))
        for bit in range(16)
    ]


def format_bitfield_details(raw_value: Optional[int], info: RegisterInfo) -> str:
    if raw_value is None:
        return "–"
    raw = int(raw_value) & 0xFFFF
    lines = [f"RAW={raw} / 0x{raw:04X} / {raw:016b}"]
    lines.extend(
        f"B{bit}: {description}" for bit, _label, description, active
        in bitfield_states(raw, info.bit_map, info.bit_descriptions) if active
    )
    return "\n".join(lines)


def _decode_bit_map(raw_value: int, bit_map: Optional[Dict[int, str]], *, compact: bool = False) -> str:
    raw_value = int(raw_value) & 0xFFFF
    if compact:
        return "; ".join(
            label for _bit, label, _description, active
            in bitfield_states(raw_value, bit_map) if active
        ) or "Keine aktiven Bits"
    if not bit_map:
        return f"{raw_value} / 0x{raw_value:04X} / {raw_value:016b}"
    hits = []
    for bit, label, _description, active in bitfield_states(raw_value, bit_map):
        if active and bit in bit_map:
            hits.append(f"B{bit}: {label}")
    mask = f"0x{raw_value:04X} / {raw_value:016b}"
    # Unknown bits stay visible as raw bits, without invented labels.
    return mask + (": " + "; ".join(hits) if hits else "")

def _temperature_unit(unit: Optional[str]) -> str:
    unit = str(unit or "").strip()
    if unit == "K":
        return "K"
    return "°C"


def _append_display_unit(text: str, unit: Optional[str]) -> str:
    unit = str(unit or "").strip()
    if not unit:
        return text
    return f"{text} {unit}".strip()


def format_value_by_type(
    raw_value: Optional[int],
    dtype: str,
    value_map: Optional[Dict[int, str]] = None,
    bit_map: Optional[Dict[int, str]] = None,
    unit: Optional[str] = None,
    *,
    compact: bool = False,
) -> str:
    if raw_value is None:
        return "–"
    signed = s16(raw_value)
    dtype = (dtype or "RAW").upper()
    if dtype in ("UINT16", "UNSIGNED INT16"):
        return str(int(raw_value) & 0xFFFF)
    if dtype in ("INT16", "SIGNED INT16"):
        return str(signed)
    if dtype == "HZ_LOW8":
        return f"{int(raw_value) & 0xFF} Hz"
    if dtype in ("TEMP_OFFSET55", "TEMP_OFFSET55_LOW8"):
        value = int(raw_value) & (0xFF if dtype.endswith("LOW8") else 0xFFFF)
        return f"{value - 55} °C"
    if dtype == "BYTE_PAIR":
        return f"0x{int(raw_value) & 0xFFFF:04X}: High={(int(raw_value) >> 8) & 0xFF}, Low={int(raw_value) & 0xFF}"
    if dtype == "YEAR_2000":
        return str(2000 + (int(raw_value) & 0xFFFF))
    if value_map and raw_value in value_map:
        return f"{raw_value} = {value_map[raw_value]}"
    if value_map and signed in value_map:
        return f"{signed} = {value_map[signed]}"
    if bit_map or dtype in ("FAULT_BITS", "BITFIELD"):
        return _decode_bit_map(raw_value, bit_map, compact=compact)
    if dtype in ("TEMP", "TEMP1"):
        return f"{signed / 10.0:.1f} {_temperature_unit(unit)}"
    if dtype in ("TEMP05", "TEMP_0_5", "STEP_0_5C"):
        return f"{signed / 2.0:.1f} {_temperature_unit(unit)}"
    if dtype in ("TIME_HHMM", "HHMM"):
        return _decode_hhmm_value(raw_value)
    if dtype in ("POWER_KW_X10", "KW_X10"):
        return f"{signed / 10.0:.1f} kW"
    if dtype in ("BAR_X10", "PRESSURE_BAR_X10"):
        return f"{signed / 10.0:.1f} bar"
    if dtype in ("AMP_X2", "CURRENT_A_X2"):
        return f"{signed / 2.0:.1f} A"
    if dtype in ("AMP_X10", "CURRENT_A_X10"):
        return f"{signed / 10.0:.1f} A"
    if dtype in ("VOLT", "VOLTS", "V"):
        return f"{signed} V"
    if dtype in ("WATT", "WATTS", "POWER_W"):
        return f"{signed} W"
    if dtype in ("RPM", "FAN_RPM"):
        return f"{signed} rpm"
    if dtype in ("KWH_PER_H", "KW_PER_H"):
        return f"{signed} kW/h"
    if dtype in ("KWH", "ENERGY_KWH"):
        return f"{signed} kWh"
    if dtype in ("VERSION_X10", "DISPLAY_VERSION_X10"):
        return f"V{signed / 10.0:.1f}"
    if dtype in ("FLOW_M3H_X100", "FLOW_X100"):
        return f"{signed / 100.0:.2f} m³/h"
    if dtype in ("FLOW_M3H_X10", "FLOW_X10"):
        return f"{signed / 10.0:.1f} m³/h"
    if dtype in ("COP_X100", "COP100"):
        return f"{signed / 100.0:.2f}"
    if dtype in ("MINUTES", "MIN"):
        return f"{signed} min"
    if dtype in ("SECONDS", "SEC"):
        return f"{signed} s"
    if dtype in ("HOURS", "HOUR"):
        return f"{signed} h"
    if dtype in ("DAYS", "DAY"):
        return f"{signed} days"
    if dtype in ("HZ", "FREQUENCY_HZ"):
        return f"{signed} Hz"
    if dtype in ("STEPS_N", "EEV_STEPS", "STEPS"):
        return f"{signed} N"
    if dtype in ("PERCENT", "PCT"):
        return f"{signed} %"
    if dtype in ("TIMER_BITPAIR", "DAYPAIR"):
        low = raw_value & 0xFF
        high = (raw_value >> 8) & 0xFF
        return f"low: {_decode_timer_bit_byte(low)} | high: {_decode_timer_bit_byte(high)}"
    if dtype in ("TIMER_MODE", "MODE_0_4", "SG_MODE", "RUN_MODE"):
        return f"{signed}"
    if dtype in ("DIGI5",):
        return _append_display_unit(f"{signed / 10.0:.1f}", unit)
    if dtype == "DIGI6":
        return _append_display_unit(f"{signed / 1000.0:.3f}", unit)
    if dtype == "DIGI19":
        return _append_display_unit(f"{signed / 100.0:.2f}", unit)
    if dtype == "DIGI4":
        return _append_display_unit(f"{signed / 5.0:.1f}", unit)
    if dtype == "DIGI1":
        return _append_display_unit(f"{signed}", unit)
    if dtype == "DIGI9":
        return _append_display_unit(f"{signed} raw / evtl. {signed / 10.0:.1f}", unit)
    return _append_display_unit(str(signed), unit)


def is_possible_bus_addr(value: int) -> bool:
    # Modbus-RTU normale Slave-Adressen: 1..247.
    # 0 ist Broadcast. Auf dem Display-Bus werden die grossen zyklischen
    # Hauptdatenbloecke als FC16-Broadcast (Unit 0x00) gesendet; die muessen
    # fuer den Passiv-Logger sichtbar bleiben.
    # Warmlink nutzt hier bisher 0x63, wir lassen aber bewusst alle gueltigen
    # Adressen zu, damit andere Teilnehmer/Warmlink-Frames sichtbar werden.
    return 0 <= value <= 247


def is_frame_header_at(buf: bytearray, pos: int) -> bool:
    return (
        0 <= pos < len(buf) - 1
        and is_possible_bus_addr(buf[pos])
        and buf[pos + 1] in SUPPORTED_FUNCTIONS
    )


def next_frame_pos(buf: bytearray, start: int) -> int:
    # Suche nach beliebiger Bus-Adresse + unterstütztem Funktionscode.
    # Der simple Byte-Scan ist hier absichtlich robuster als find(0x10),
    # weil inzwischen auch FC03 auftaucht.
    for j in range(max(0, start + 1), len(buf) - 1):
        if is_frame_header_at(buf, j):
            return j
    return -1


def _ret(slave_addr: int, func: int, typ: int, length_field: int, payload: bytes,
         trailer: bytes, raw: bytes, j: int, end_frame: int, mode: str):
    return slave_addr, func, typ, length_field, payload, trailer, raw, j, end_frame, mode


def parse_frame_at(buf: bytearray, j: int, max_words: int = 512):
    n = len(buf)
    if n - j < 2:
        return INCOMPLETE
    slave_addr = buf[j]
    func = buf[j + 1]
    if not is_possible_bus_addr(slave_addr) or func not in SUPPORTED_FUNCTIONS:
        return None

    if func == MODBUS_FUNC_READ_HOLDING:
        # FC03 Request:  addr 03 start_hi start_lo qty_hi qty_lo crc_lo crc_hi
        # FC03 Response: addr 03 byte_count data... crc_lo crc_hi
        # Wichtig: Requests mit Startadresse 0x05xx sehen sonst wie eine
        # unvollstaendige Response mit byte_count=0x05 aus. Deshalb zuerst
        # das feste 8-Byte-Request-Format per CRC pruefen.
        if n - j >= 8:
            raw8 = bytes(buf[j:j + 8])
            if crc_check_frame(raw8)[0]:
                typ = struct.unpack_from(">H", raw8, 2)[0]
                quantity = struct.unpack_from(">H", raw8, 4)[0]
                if 1 <= quantity <= max_words:
                    payload = raw8[2:6]
                    trailer = raw8[6:8]
                    return _ret(slave_addr, func, typ, quantity, payload, trailer, raw8, j, j + 8, "read-request")

        if n - j < 5:
            return INCOMPLETE

        byte_count = buf[j + 2]
        if 0 < byte_count <= max_words * 2:
            end_frame = j + 3 + byte_count + 2
            if n < end_frame:
                return INCOMPLETE
            raw = bytes(buf[j:end_frame])
            if crc_check_frame(raw)[0]:
                payload = raw[3:3 + byte_count]
                trailer = raw[-2:]
                return _ret(slave_addr, func, 0, byte_count, payload, trailer, raw, j, end_frame, "read-response")

        if n - j < 8:
            return INCOMPLETE
        return None

    if func == MODBUS_FUNC_WRITE_SINGLE:
        # FC06 Request und Response haben identisches 8-Byte-Format:
        # addr 06 register value crc
        if n - j < 8:
            return INCOMPLETE
        raw8 = bytes(buf[j:j + 8])
        if crc_check_frame(raw8)[0]:
            typ = struct.unpack_from(">H", raw8, 2)[0]
            payload = raw8[4:6]
            trailer = raw8[6:8]
            return _ret(slave_addr, func, typ, 1, payload, trailer, raw8, j, j + 8, "write-single")
        return None

    if func != MODBUS_FUNC_WRITE_MULTIPLE:
        return None

    if n - j < 6:
        return INCOMPLETE

    typ = struct.unpack_from(">H", buf, j + 2)[0]
    quantity = struct.unpack_from(">H", buf, j + 4)[0]

    if quantity > max_words:
        return None

    # FC16 Request: addr 10 start qty byte_count data crc
    # Das deckt kurze Einzelwrites UND die grossen 90-Wort-Statusframes ab.
    if n - j >= 7:
        byte_count = buf[j + 6]
        if quantity > 0 and byte_count == quantity * 2 and byte_count <= max_words * 2:
            end_frame = j + 7 + byte_count + 2
            if n < end_frame:
                return INCOMPLETE
            raw = bytes(buf[j:end_frame])
            if not crc_check_frame(raw)[0]:
                # Meist kein echtes Frame, sondern z. B. eingebettetes "02 10 ..." im Payload.
                return None
            payload = raw[6:7 + byte_count]  # Bytecount + Daten
            trailer = raw[-2:]
            if quantity >= 16 and (typ in WORD_LEN_TYPES or byte_count == 0xB4):
                mode = "word-frame"
            elif quantity == 1:
                mode = "short-write"
            else:
                mode = "write-request"
            return _ret(slave_addr, func, typ, quantity, payload, trailer, raw, j, end_frame, mode)

    # FC16 Response/ACK: addr 10 start qty crc
    if n - j < 8:
        return INCOMPLETE
    raw8 = bytes(buf[j:j + 8])
    if crc_check_frame(raw8)[0]:
        payload = b""
        trailer = raw8[6:8]
        return _ret(slave_addr, func, typ, quantity, payload, trailer, raw8, j, j + 8, "write-response")

    return None


def find_frames(buf: bytearray, max_len: int = 512):
    """Remove and return complete frames while preserving an incomplete tail.

    ``parse_frame_at`` returns offsets relative to the current buffer.  Consume
    each complete frame immediately so those offsets can never become stale if
    the next candidate is incomplete.
    """
    frames = []
    while True:
        j = next_frame_pos(buf, -1)
        if j < 0:
            # Kein sicherer Frame-Anfang gefunden: nur kleines Resync-Fenster
            # behalten. A possible unit byte at the end must survive recv().
            keep_from = max(0, len(buf) - 32)
            if keep_from > 0:
                del buf[:keep_from]
            break

        parsed = parse_frame_at(buf, j, max_len)

        if parsed is INCOMPLETE:
            # TCP darf Modbus-Frames beliebig zerstueckeln.
            # Den gesamten angefangenen Frame behalten und beim naechsten recv()
            # fortsetzen. Nicht in eingebettete Marker wie "02 10 07 D1" resyncen.
            if j > 0:
                del buf[:j]
            break

        if parsed is None:
            # This marker cannot start a valid frame. Drop it and rescan the
            # remaining bytes, rather than retaining offsets into old data.
            del buf[:j + 1]
            continue

        frames.append(parsed)
        del buf[:parsed[8]]

    return frames


def word_frame_words(payload: bytes, length_field: int) -> Tuple[Optional[int], List[int]]:
    if not payload:
        return None, []
    prefix = payload[0]
    data = payload[1:1 + length_field * 2]
    return prefix, u16be_words(data)


def write_request_words(payload: bytes, quantity: int) -> Tuple[Optional[int], List[int]]:
    if not payload:
        return None, []
    byte_count = payload[0]
    data = payload[1:1 + byte_count]
    return byte_count, u16be_words(data[:quantity * 2])


def generic_payload_words(payload: bytes) -> List[int]:
    return u16be_words(payload)


def extract_register_blocks(typ: int, length_field: int, payload: bytes, mode: str):
    blocks = []
    if mode == "word-frame":
        prefix, words = word_frame_words(payload, length_field)
        meta = bytes([prefix]) if prefix is not None else b""
        blocks.append((typ, typ, 7, meta, words, "word-frame"))
        return blocks

    if mode in ("short-write", "write-request"):
        byte_count, words = write_request_words(payload, length_field)
        meta = bytes([byte_count]) if byte_count is not None else b""
        blocks.append((typ, typ, 7, meta, words, mode))
        return blocks

    if mode == "write-single":
        words = u16be_words(payload)
        blocks.append((typ, typ, 4, b"", words, mode))
        return blocks

    if mode == "read-response":
        # Ohne vorherige Request-Zuordnung ist die Startadresse nicht sicher bekannt.
        return blocks

    pos = 0
    while True:
        idx = payload.find(b"\x02\x10", pos)
        if idx < 0:
            break
        if idx + 8 > len(payload):
            break
        block_type = struct.unpack_from(">H", payload, idx + 2)[0]
        meta = payload[idx + 4:idx + 8]
        data = payload[idx + 8:]
        words = u16be_words(data)
        if words and 0x0001 <= block_type <= 0x6FFF:
            blocks.append((block_type, block_type, idx, meta, words, "marker-scan"))
        pos = idx + 2
    return blocks


def decode_frame(parsed, regmap: RegisterMap) -> DecodedFrame:
    slave_addr, func, typ, length_field, payload, trailer, raw, _start, _end, mode = parsed
    crc_ok, crc_got, crc_calc = crc_check_frame(raw)
    registers: List[DecodedRegister] = []
    ts = time.time()

    for block_type, base, _offset, _meta, words, _note in extract_register_blocks(typ, length_field, payload, mode):
        context = {base + idx: value for idx, value in enumerate(words)}
        for idx, raw_value in enumerate(words):
            reg = base + idx
            info = regmap.get(reg)
            # Explicit direct-mainboard definitions in the 8xxx range are not
            # unknown Warmlink service words, even when observed on slave 0x63.
            service_meta = (
                None if (info.metadata or {}).get("interface") == "direct_user_modbus"
                else warmlink_service_metadata(slave_addr, reg)
            )
            name = str(service_meta["name"]) if service_meta else info.name
            dtype = str(service_meta["type"]) if service_meta else info.dtype
            registers.append(DecodedRegister(
                slave_addr=slave_addr,
                reg=reg,
                index=idx,
                frame_type=block_type,
                raw_value=raw_value,
                signed_value=s16(raw_value),
                display_value=(format_value_by_type(raw_value, dtype) if service_meta
                               else format_register_value(raw_value, info, context)),
                name=name,
                dtype=dtype,
                timestamp=ts,
            ))

    return DecodedFrame(
        slave_addr=slave_addr,
        func=func,
        typ=typ,
        length_field=length_field,
        payload=payload,
        trailer=trailer,
        raw=raw,
        mode=mode,
        registers=registers,
        crc_ok=crc_ok,
        crc_got=crc_got,
        crc_calc=crc_calc,
    )


def numeric_value_by_type(raw_value: int, dtype: str) -> float:
    signed = s16(raw_value)
    dtype = (dtype or "RAW").upper()
    if dtype in ("UINT16", "UNSIGNED INT16", "BYTE_PAIR"):
        return float(int(raw_value) & 0xFFFF)
    if dtype == "HZ_LOW8":
        return float(int(raw_value) & 0xFF)
    if dtype in ("TEMP_OFFSET55", "TEMP_OFFSET55_LOW8"):
        return float((int(raw_value) & (0xFF if dtype.endswith("LOW8") else 0xFFFF)) - 55)
    if dtype == "YEAR_2000":
        return float(2000 + (int(raw_value) & 0xFFFF))
    if dtype in ("TEMP", "TEMP1"):
        return signed / 10.0
    if dtype in ("TEMP05", "TEMP_0_5", "STEP_0_5C"):
        return signed / 2.0
    if dtype in ("DIGI5", "POWER_KW_X10", "KW_X10", "BAR_X10", "PRESSURE_BAR_X10", "FLOW_M3H_X10", "FLOW_X10", "AMP_X10", "CURRENT_A_X10"):
        return signed / 10.0
    if dtype in ("FLOW_M3H_X100", "FLOW_X100", "COP_X100", "COP100"):
        return signed / 100.0
    if dtype in ("AMP_X2", "CURRENT_A_X2"):
        return signed / 2.0
    if dtype in ("VOLT", "VOLTS", "V", "WATT", "WATTS", "POWER_W", "RPM", "FAN_RPM", "KWH_PER_H", "KW_PER_H", "KWH", "ENERGY_KWH"):
        return float(signed)
    if dtype == "DIGI6":
        return signed / 1000.0
    if dtype == "DIGI19":
        return signed / 100.0
    if dtype == "DIGI4":
        return signed / 5.0
    return float(signed)


def decode_read_response_registers(frame: DecodedFrame, start_reg: int, regmap: RegisterMap) -> List[DecodedRegister]:
    words = u16be_words(frame.payload)
    ts = time.time()
    regs: List[DecodedRegister] = []
    context = {start_reg + idx: value for idx, value in enumerate(words)}
    for idx, raw_value in enumerate(words):
        reg_no = start_reg + idx
        info = regmap.get(reg_no)
        service_meta = (
            None if (info.metadata or {}).get("interface") == "direct_user_modbus"
            else warmlink_service_metadata(frame.slave_addr, reg_no)
        )
        name = str(service_meta["name"]) if service_meta else info.name
        dtype = str(service_meta["type"]) if service_meta else info.dtype
        regs.append(DecodedRegister(
            slave_addr=frame.slave_addr,
            reg=reg_no,
            index=idx,
            frame_type=start_reg,
            raw_value=raw_value,
            signed_value=s16(raw_value),
            display_value=(format_value_by_type(raw_value, dtype) if service_meta
                           else format_register_value(raw_value, info, context)),
            name=name,
            dtype=dtype,
            timestamp=ts,
        ))
    return regs


def get_write_value(payload: bytes) -> Optional[int]:
    if payload and payload[0] == 0x02 and len(payload) >= 3:
        return (payload[1] << 8) | payload[2]
    return None


def decode_contact_bits(value: int, definition=None) -> List[Tuple[int, int, str, str, str]]:
    if definition is None:
        from cloud.register_resolver import current_register_definitions

        definition = current_register_definitions().get("2034", {})
    names = definition.get("bit_map", {})
    descriptions = definition.get("bit_descriptions", {})
    active_low = definition.get("contact_active_low_bits", [])
    unassigned = definition.get("contact_unassigned_bits", [])
    unknown_polarity = definition.get("contact_unknown_polarity_bits", [])
    rows = []
    for bit in range(16):
        bit_value = (value >> bit) & 1
        name = names.get(str(bit), f"Bit {bit} / unbekannt")
        if bit in unassigned or bit in unknown_polarity:
            state = "–"
            polarity = "Unbelegt" if bit in unassigned else "Polarität offen"
        else:
            inverted = bit in active_low
            state = "Ein" if bool(bit_value) != inverted else "Aus"
            polarity = "0=ein / 1=aus" if inverted else "0=aus / 1=ein"
        meaning = descriptions.get(str(bit), polarity)
        rows.append((bit, bit_value, name, state, meaning))
    return rows


def decode_system_io_status_2146(value: int) -> Dict[str, Any]:
    """Decode practical runtime states exported through MAIN:2146.

    Fixed capability/baseline bits remain available in the raw value and the
    register map. This helper intentionally focuses on states that are useful
    to an operator or for diagnostics.
    """
    raw = int(value) & 0xFFFF
    summer_shutdown = bool(raw & 0x0010)
    s10_control_active = bool(raw & 0x0040)
    io_qualification_inhibit = bool(raw & 0x0100)
    hyd61_status_bit1 = bool(raw & 0x0002)
    v35_capability_bit = bool(raw & 0x0200)

    if io_qualification_inhibit:
        s10_state = "Qualifizierung / Inhibit – S10-Steuerpfad gesperrt"
    elif s10_control_active:
        s10_state = "S10-Hardwaresteuerung aktiv / freigegeben"
    else:
        s10_state = "S10-Hardwaresteuerung nicht aktiv"

    return {
        "raw": raw,
        "summer_shutdown": summer_shutdown,
        "s10_control_active": s10_control_active,
        "io_qualification_inhibit": io_qualification_inhibit,
        "hyd61_status_bit1": hyd61_status_bit1,
        "v35_capability_bit": v35_capability_bit,
        "s10_state": s10_state,
    }


def guess_device_name(slave_addr: int, crc_ok: bool = True) -> str:
    """Kurze, gut lesbare Rollen der bisher beobachteten Bus-Adressen.

    Wichtig: Bei Modbus-RTU ist die Adresse in Request-Frames die Zieladresse,
    nicht zwingend der physische Sender. Die Texte beschreiben daher bewusst,
    was diese Adresse auf dem jeweiligen Bus darstellt bzw. welche Frames wir
    bisher dort gesehen haben.
    """
    if slave_addr == 0x00:
        return "Broadcast 0x00: WP sendet echte Live-/Statuspakete 2001/2091; keine Antwort erwartet"
    if slave_addr == DEFAULT_BUS_ADDR:
        return "Warmlink/WP 0x63: normaler Warmlink-Modbus am Außengerät"
    if slave_addr == 0x01:
        return "Displaybus 0x01: WP-/Kopf-Rohstatus; 2099/51 lesbar, in Hauptliste virtuell 91099-91149"
    if slave_addr == 0x02:
        if not crc_ok:
            return "0x02: evtl. Resync/Marker, erst bei CRC OK bewerten"
        return "Displaybus 0x02: 3001/21 wird angefragt; Rolle noch unklar, bisher nur Diagnose"
    if slave_addr == 0x03:
        return "Display/DWIN 0x03: 3001-3021 lesbar; Parameterbedienwerte über 23xx/0BC3"
    if slave_addr == 0x04:
        return "Displaybus 0x04: interner Teilnehmer/Ziel; fragt 1011-1024, Rolle noch offen"
    if slave_addr == 0x05:
        return "Displaybus 0x05: interner Teilnehmer; liest 2000/90, schreibt 1001/90 Nullblock - nicht übernehmen"
    if slave_addr == 0x06:
        return "Displaybus 0x06: Test-/Reserveadresse, keine gesicherte Rolle"
    if 1 <= slave_addr <= 247:
        return "unbekannter Modbus-Teilnehmer / bisher keine Zuordnung"
    return "ungültige Modbus-Adresse"


class WarmlinkSocketClient:
    def __init__(self, host: str, port: int, timeout: float = 1.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=10.0)
        self.sock.settimeout(self.timeout)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)

    def is_connected(self) -> bool:
        return self.sock is not None

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def recv(self, size: int = 4096) -> bytes:
        if not self.sock:
            raise RuntimeError("Nicht verbunden")
        return self.sock.recv(size)

    def send(self, data: bytes):
        if not self.sock:
            raise RuntimeError("Nicht verbunden")
        self.sock.sendall(data)


class ModbusSerialClient:
    """Einfacher Modbus-RTU Byte-Transport ueber lokalen COM-Port.

    Erwartet bereits fertig gebaute RTU-Frames inkl. CRC. Damit koennen Warmlink,
    Standard-Modbus und Display-Modbus denselben Frame-Builder nutzen.
    """
    def __init__(self, port: str, baudrate: int = 9600, parity: str = "N", bytesize: int = 8, stopbits: float = 1.0, timeout: float = 0.5):
        self.port = port
        self.baudrate = int(baudrate)
        self.parity = str(parity or "N").upper()[0]
        self.bytesize = int(bytesize)
        self.stopbits = float(stopbits)
        self.timeout = timeout
        self.ser = None

    def connect(self):
        if serial is None:
            raise RuntimeError("pyserial ist nicht installiert. Bitte 'pip install pyserial' ausfuehren.")
        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=self.bytesize,
            parity=self.parity,
            stopbits=self.stopbits,
            timeout=self.timeout,
            write_timeout=2.0,
            rtscts=False,
            dsrdtr=False,
            xonxoff=False,
        )

    def is_connected(self) -> bool:
        return self.ser is not None and bool(getattr(self.ser, "is_open", False))

    def close(self):
        if self.ser:
            try:
                self.ser.close()
            finally:
                self.ser = None

    def recv(self, size: int = 4096) -> bytes:
        if not self.ser:
            raise RuntimeError("Nicht verbunden")
        data = self.ser.read(size)
        if not data:
            raise socket.timeout()
        return data

    def send(self, data: bytes):
        if not self.ser:
            raise RuntimeError("Nicht verbunden")
        self.ser.write(data)
        self.ser.flush()
