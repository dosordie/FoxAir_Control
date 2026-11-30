"""Brief offscreen checks for the new settings and timer/curve tabs."""
import json
import socket
from types import SimpleNamespace

import pytest

import foxair_phnix_control as gui
from cloud.warmlink_codes import cloud_modbus_register
from core.foxair_phnix_core import build_read_frame, crc_bytes_le, decode_frame, find_frames
from core.modbus_tcp import HEADER, ModbusTcpSession
from test_csv_logger_transport import wait_for
from test_warmlink_request_scheduler import application, window


def test_followup_tabs_and_separate_tcp_profile(window):
    window.backend_combo.setCurrentIndex(window.backend_combo.findData("standard_modbus"))
    window._set_backend_settings("standard_modbus", "tcp", "gateway", 10001, 1, False)
    settings = gui.CommunicationSettingsDialog(window)
    settings.modbus_tcp_cb.setChecked(True)
    assert settings._selected_transport() == "modbus_tcp"
    assert settings.port_spin.value() == 502
    settings.port_spin.setValue(1502)
    settings._save_current_fields_to_selected_backend()

    reopened = gui.CommunicationSettingsDialog(window)
    assert reopened.modbus_tcp_cb.isChecked() and reopened.port_spin.value() == 1502
    reopened.modbus_tcp_cb.setChecked(False)
    assert reopened._selected_transport() == "tcp"
    assert reopened.port_spin.value() == 10001
    assert reopened.host_edit.text() == "gateway"

    window.worker.transport = "modbus_tcp"
    window.worker.modbus_tcp = ModbusTcpSession()
    window.apply_communication_settings("standard_modbus", save=False)
    window.send_read_request(2048, 1)
    window.worker._flush_write_queue()
    request = window.worker.modbus_tcp.pending
    reply = HEADER.pack(request.transaction, 0, 5, 1) + bytes.fromhex("03 02 00 65")
    [(_, frame, error)] = window.worker.modbus_tcp.receive(reply)
    assert not error
    window.on_frame_decoded(frame)
    assert window.latest_regs[2048].raw_value == 101
    assert "MBAP" in window.last_crc_label.text()

    timers = gui.OnOffTimerEditorDialog(window)
    timers.tabs.setCurrentIndex(9)
    for register, value in ((1330, 0x0800), (1331, 0x1800), (1333, 0xA589)):
        timers.update_from_live_register(SimpleNamespace(reg=register, raw_value=value), force=True)
    assert [(r, value) for r, value, _ in timers.timer_values()] == [
        (1330, 0x0800), (1331, 0x1800), (1333, 0xA589),
    ]
    timers.fields[9]["active_cb"].setChecked(False)
    assert timers.timer_values()[-1][:2] == (1333, 0xA509)

    curve = gui.ATCompensationDialog(window)
    curve.at_tabs.setCurrentIndex(1)
    window.last_values.update({1077: 2, 1079: 345, 1135: 500, 1164: 150, 2165: 376,
                               **dict.fromkeys(range(1381, 1387), 312)})
    for register, value in window.last_values.items():
        curve.update_from_live_register(SimpleNamespace(reg=register, raw_value=value))
    curve.refresh_from_live()
    assert curve.zone2.mode_combo.currentData() == 2
    assert curve.zone2.current_target_label.text() == "37.6 °C"
    assert curve.zone2.curve_canvas.points[0] == (-20.0, 31.2, False)
    assert curve.zone2.curve_canvas.points[3] == (0.0, 34.5, False)
    curve.zone2.curve_canvas.pointDragged.emit(3, 37.5)
    assert curve.zone2.offset_spin.value() == 37.5
    assert curve.zone2.curve_canvas.points[3] == (0.0, 37.5, False)
    assert curve.write_curve_btn.isEnabled()
    writes = []
    curve._confirm_write = lambda *_args: True
    window.control_write_registers = lambda values, *_args, **_kwargs: writes.extend(values)
    curve.write_curve_btn.click()
    assert [(r, raw) for r, raw, _ in writes] == [
        (1381, 312), (1382, 312), (1383, 312), (1079, 375), (1384, 312), (1385, 312), (1386, 312),
    ]

    parameters = gui.ParameterSettingsDialog(window)
    offsets = {item["reg"]: item["display_code"] for item in parameters._items}
    assert offsets[1212] == "R200" and offsets[1355] == "R207"
    assert offsets[1022] == "P200"
    assert parameters.BLOCK_SHORT_DESCRIPTIONS["DP"] == "Taupunkt"
    assert cloud_modbus_register("compensate_offset") == 1235
    for dialog in (parameters, curve, timers, reopened, settings):
        dialog.close()


@pytest.mark.parametrize(("backend", "transport"), (
    ("standard_modbus", "tcp"), ("standard_modbus", "modbus_tcp"),
    ("display_modbus", "tcp"),
))
def test_status_poll_reads_two_blocks_per_cycle(window, backend, transport):
    window._set_backend_settings(backend, transport, "gateway", 1502, 7, False)
    window.apply_communication_settings(backend, save=False)
    window.worker.transport = transport
    window.worker.modbus_tcp = ModbusTcpSession() if transport == "modbus_tcp" else None
    window.settings.update(auto_poll_live_values=True, live_poll_interval_s=17)
    window._apply_live_poll_timer_state()
    assert window.live_poll_timer.interval() == 17000
    window._live_poll_tick()
    window._live_poll_tick()  # A slow first reply cannot stack another poll.
    assert [(r["addr"], r["quantity"]) for r in window.pending_read_requests] == [(2001, 90)]
    window.worker._flush_write_queue()
    payload = bytes((3, 180)) + bytes(180)
    if session := window.worker.modbus_tcp:
        [(_, frame, error)] = session.receive(HEADER.pack(session.pending.transaction, 0, len(payload) + 1, 7) + payload)
        assert not error
    else:
        rtu = bytes((7,)) + payload
        [parsed] = find_frames(bytearray(rtu + crc_bytes_le(rtu)))
        frame = decode_frame(parsed, window.regmap)
    window.on_frame_decoded(frame)
    assert window.live_poll_next.isActive()
    window.live_poll_next.stop()
    window._live_poll_read_next()
    assert [(r["addr"], r["quantity"], r["slave_addr"]) for r in window.pending_read_requests] == [(2091, 90, 7)]
    window.settings["auto_poll_live_values"] = False
    window._apply_live_poll_timer_state()
    assert not window.live_poll_timer.isActive() and not window.live_poll_next.isActive()


def test_legacy_lte_profile_survives_save_and_connects_over_rtu(window):
    window.worker.running = False
    window.worker = None
    window.connected = False
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        server.settimeout(2)
        host, port = server.getsockname()
        with open(window.settings_path, "w", encoding="utf-8") as settings_file:
            json.dump({"backend": "warmlink_raw", "host": host, "port": port, "transport": "tcp",
                       "unit_id": 1, "auto_poll_live_values": True,
                       "backend_settings": {"standard_modbus": {"transport": "modbus_tcp"}}}, settings_file)
        window.settings = window._load_settings()
        window.apply_communication_settings("warmlink_raw", save=False)
        window._save_settings(sync_main_fields=False)
        window.settings = window._load_settings()
        window.apply_communication_settings("warmlink_raw", save=False)
        assert window.current_unit_id() == 0x63
        try:
            window.connect_to_device()
            with server.accept()[0] as incoming:
                incoming.settimeout(2)
                wait_for(lambda: window.connected)
                window.write_bus_edit.setText("0x01")
                window._live_poll_tick()
                assert incoming.recv(8, socket.MSG_WAITALL) == build_read_frame(2001, 90, slave_addr=0x63)
                reply = bytes((0x63, 3, 180)) + bytes(180)
                incoming.sendall(reply + crc_bytes_le(reply))
                wait_for(lambda: 2001 in window.latest_regs)
                wait_for(lambda: bool(window.warmlink_read_scheduler.active)
                         and window.warmlink_read_scheduler.active["addr"] == 2091)
                assert incoming.recv(8, socket.MSG_WAITALL) == build_read_frame(2091, 90, slave_addr=0x63)
        finally:
            window.disconnect_from_device()
            wait_for(lambda: window.thread is None)
