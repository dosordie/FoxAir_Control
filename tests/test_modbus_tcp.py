import pytest

from core.foxair_phnix_core import (
    build_read_frame, build_write_registers_frame, build_write_single_frame, crc_bytes_le, find_frames,
)
from core.modbus_tcp import HEADER, ModbusTcpSession, framing_hint


def adu(transaction, unit, pdu):
    return HEADER.pack(transaction, 0, len(pdu) + 1, unit) + pdu


def test_fc03_25_registers_and_stream_boundaries():
    session = ModbusTcpSession()
    context = object()
    assert session.send(build_read_frame(1001, 25, 1), 0, context) == bytes.fromhex(
        "00 01 00 00 00 06 01 03 03 E9 00 19"
    )
    pdu = b"\x03\x32" + bytes(range(50))
    response = adu(1, 1, pdu)
    unrelated = adu(1, 2, pdu) + adu(2, 1, pdu)
    assert session.receive(unrelated + response[:6]) == []
    assert session.receive(response[6:24]) == []
    [(request, frame, error)] = session.receive(response[24:] + response)
    assert not error and request.context is context
    assert frame.typ == 1001 and frame.length_field == 25
    assert frame.payload == bytes(range(50))
    assert frame.raw == response and frame.transaction_id == 1
    assert session.pending is None and not session.buffer

    rtu_pdu = bytes([1]) + pdu
    rtu = rtu_pdu + crc_bytes_le(rtu_pdu)
    assert find_frames(bytearray(rtu))[0][4] == bytes(range(50))
    assert "RTU-Telegramm" in framing_hint(rtu, native_tcp=True)
    assert "MBAP-Telegramm" in framing_hint(response, native_tcp=False)
    assert "ohne RTU-CRC" in framing_hint(rtu_pdu, native_tcp=False)


@pytest.mark.parametrize("builder,args,reply,quantity", [
    (build_write_single_frame, (1492, 258, 1), bytes.fromhex("06 05 D4 01 02"), 1),
    (build_write_registers_frame, (1326, [0x0800, 0x1800], 1), bytes.fromhex("10 05 2E 00 02"), 2),
])
def test_write_ack_must_match_address_and_echo(builder, args, reply, quantity):
    session = ModbusTcpSession()
    rtu = builder(*args)
    assert session.send(rtu, 0) == adu(1, 1, rtu[1:-2])
    [(request, frame, error)] = session.receive(adu(1, 1, reply))
    assert not error and frame.mode == "write-response"
    assert frame.typ == args[0] and frame.length_field == quantity
    assert frame.payload == (reply[-2:] if reply[0] == 6 else b"")

    session.send(rtu, 1)
    [(request, frame, error)] = session.receive(adu(2, 1, reply[:-1] + b"\xff"))
    assert frame is None and "Unpassende" in error


def test_exception_timeout_late_response_and_invalid_length():
    session = ModbusTcpSession()
    request = build_read_frame(1001, 1, 1)
    session.send(request, 0)
    assert session.expire(2) is None
    assert session.expire(3).address == 1001
    session.send(request, 3)
    assert session.receive(adu(1, 1, b"\x03\x02\x00\x01")) == []
    [(sent, frame, error)] = session.receive(adu(2, 1, b"\x83\x02"))
    assert frame is None and error == "Modbus-Exception 0x02"
    with pytest.raises(ValueError, match="MBAP"):
        session.receive(HEADER.pack(2, 0, 255, 1))


def test_reader_worker_writes_mbap_and_emits_correlated_frame(monkeypatch):
    import foxair_phnix_control as gui

    class Socket:
        def __init__(self, *args, **kwargs):
            self.replies = iter([b"\0\x01\0", bytes.fromhex("00 00 05 01 03 02 12 34"), b""])
            self.sent = []

        def connect(self):
            pass

        def is_connected(self):
            return True

        def send(self, data):
            self.sent.append(data)

        def recv(self, size):
            return next(self.replies)

        def close(self):
            pass

    wire = Socket()
    monkeypatch.setattr(gui, "WarmlinkSocketClient", lambda *args, **kwargs: wire)
    worker = gui.ReaderWorker("localhost", 502, gui.RegisterMap(""), transport="modbus_tcp")
    frames = []
    worker.frame_decoded.connect(frames.append)
    request = {"tcp_queued": True}
    worker.enqueue_read(1001, 1, slave_addr=1, request_context=request)
    worker.run()
    assert wire.sent == [adu(1, 1, bytes.fromhex("03 03 E9 00 01"))]
    assert len(frames) == 1 and frames[0].request_context is request
    assert frames[0].payload == b"\x12\x34"
    assert request["tcp_queued"] is False
