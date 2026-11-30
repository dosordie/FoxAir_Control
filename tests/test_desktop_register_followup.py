"""Brief offscreen checks for the new settings and timer/curve tabs."""
from types import SimpleNamespace

import foxair_phnix_control as gui
from cloud.warmlink_codes import cloud_modbus_register
from core.modbus_tcp import HEADER, ModbusTcpSession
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
    window.last_values.update({1076: 345, 1077: 1, 1381: 312})
    curve.refresh_from_live()
    assert curve.zone2_mode.text() == "Ein"
    assert curve.zone2_target.text() == "34.5 °C"
    assert curve.zone2_points.item(0, 1).text() == "312"
    assert curve.zone2_points.item(3, 1).text() == "—"
    assert curve.write_curve_btn.isHidden()

    parameters = gui.ParameterSettingsDialog(window)
    offsets = {item["reg"]: item["display_code"] for item in parameters._items}
    assert offsets[1212] == "R200" and offsets[1355] == "R207"
    assert parameters.BLOCK_SHORT_DESCRIPTIONS["DP"] == "Taupunkt"
    assert cloud_modbus_register("compensate_offset") == 1235
    for dialog in (parameters, curve, timers, reopened, settings):
        dialog.close()
