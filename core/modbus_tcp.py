"""Native Modbus TCP framing and one outstanding request per gateway connection."""
from dataclasses import dataclass
import struct

from core.foxair_phnix_core import DecodedFrame, crc_check_frame

MODBUS_TCP = "modbus_tcp"
HEADER = struct.Struct(">HHHB")


def looks_like_mbap(data):
    if len(data) >= HEADER.size:
        _, protocol, length, _ = HEADER.unpack_from(data)
        return protocol == 0 and 2 <= length <= 254 and len(data) >= 6 + length
    return False


def framing_hint(data, *, native_tcp):
    if not native_tcp and looks_like_mbap(data) and data[7] in (3, 6, 16, 0x83, 0x86, 0x90):
        return "Hinweis: MBAP-Telegramm erkannt. In Modbus Standart die Checkbox „Modbus TCP“ aktivieren."
    if native_tcp and len(data) >= 5 and data[1] == 3:
        size = 5 + data[2]
        if len(data) >= size and crc_check_frame(data[:size])[0]:
            return "Hinweis: RTU-Telegramm erkannt. Für ein transparentes Gateway „Modbus TCP“ deaktivieren."
    if not native_tcp and len(data) >= 5 and data[1] == 3 and len(data) == 3 + data[2]:
        return "Hinweis: FC03-Daten ohne RTU-CRC. Gateway-Modus und Checkbox „Modbus TCP“ prüfen."
    return ""


@dataclass(frozen=True)
class Request:
    transaction: int
    unit: int
    function: int
    address: int
    value: int
    started: float
    context: object = None

    @property
    def quantity(self):
        return 1 if self.function == 6 else self.value


def encode_adu(rtu_request, transaction):
    unit = rtu_request[0]
    pdu = rtu_request[1:-2]
    return HEADER.pack(transaction, 0, len(pdu) + 1, unit) + pdu


class ModbusTcpSession:
    def __init__(self):
        self.buffer = bytearray()
        self.transaction = 0
        self.pending = None

    def send(self, rtu_request, now, context=None):
        if self.pending is not None:
            raise RuntimeError("Modbus TCP wartet bereits auf eine Antwort.")
        unit, function, address, value = struct.unpack_from(">BBHH", rtu_request)
        if not 1 <= unit <= 247:
            raise ValueError("Modbus TCP benötigt eine Unit zwischen 1 und 247.")
        self.transaction = (self.transaction + 1) & 0xFFFF
        self.pending = Request(self.transaction, unit, function, address, value, now, context)
        return encode_adu(rtu_request, self.transaction)

    def expire(self, now, timeout=3):
        if self.pending is not None and now - self.pending.started >= timeout:
            request, self.pending = self.pending, None
            return request
        return None

    def receive(self, data):
        self.buffer.extend(data)
        events = []
        while len(self.buffer) >= HEADER.size:
            transaction, protocol, length, unit = HEADER.unpack_from(self.buffer)
            if protocol or not 2 <= length <= 254:
                hint = framing_hint(self.buffer, native_tcp=True)
                raise ValueError(hint or "Modbus TCP: ungültiger MBAP-Header. Gateway-Modus prüfen.")
            end = 6 + length
            if len(self.buffer) < end:
                break
            adu = bytes(self.buffer[:end])
            del self.buffer[:end]
            request = self.pending
            if request is None or (transaction, unit) != (request.transaction, request.unit):
                continue
            self.pending = None
            function, payload = adu[7], adu[8:]
            if function == (request.function | 0x80) and len(payload) == 1:
                events.append((request, None, f"Modbus-Exception 0x{payload[0]:02X}"))
                continue
            if function == request.function == 3 and len(payload) == 1 + 2 * request.quantity and payload[0] == 2 * request.quantity:
                mode, payload = "read-response", payload[1:]
            elif (function == request.function and function in (6, 16)
                  and payload == struct.pack(">HH", request.address, request.value)):
                mode, payload = "write-response", payload[2:] if function == 6 else b""
            else:
                events.append((request, None, "Unpassende Modbus-TCP-Antwort."))
                continue
            frame = DecodedFrame(unit, function, request.address, request.quantity, payload,
                                 b"", adu, mode, [], True, 0, 0,
                                 transaction_id=transaction, request_context=request.context)
            events.append((request, frame, ""))
        return events
