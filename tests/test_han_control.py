import pytest

from cloud.cloud_write_helpers import cloud_readback_matches, validate_cloud_commands
from cloud.han_control import HAN_CONTROL_CODE, han_control_word, silent_word
from cloud.polling import CloudSession
from cloud.warmlink_api import ENDPOINT_DEVICE_CONTROL_LANG, WarmLinkCloudApi
from cloud.warmlink_codes import WARMLINK_644_DISCOVERY_CODES, cloud_hint, cloud_modbus_register
from cloud.warmlink_value_translator import translate_cloud_value
from workers import warmlink_cloud_worker as workers


def row(value, **flags):
    return {"code": HAN_CONTROL_CODE, "value": value, "supported": True, **flags}


def test_han_control_catalog_and_live_polling():
    assert cloud_modbus_register(HAN_CONTROL_CODE) == 1016
    assert HAN_CONTROL_CODE in WARMLINK_644_DISCOVERY_CODES
    assert cloud_hint(HAN_CONTROL_CODE)["cloud_silent_bit_write"] == 1
    assert not cloud_hint(HAN_CONTROL_CODE)["write_allowed"]
    session = CloudSession()
    session.classify([HAN_CONTROL_CODE], [])
    assert session.retry_codes == [HAN_CONTROL_CODE]
    session.classify([HAN_CONTROL_CODE], [row("0000000000000000")])
    assert session.live_codes == [HAN_CONTROL_CODE]
    assert translate_cloud_value(HAN_CONTROL_CODE, "0000000000000010").raw == 2
    assert translate_cloud_value(HAN_CONTROL_CODE, "2").raw is None
    with pytest.raises(ValueError, match="nicht freigegeben"):
        validate_cloud_commands(((HAN_CONTROL_CODE, "0000000000000010"),))


@pytest.mark.parametrize("bad", [None, "", "2", "0000000000000020", -1, 65536, 2.0, False])
def test_invalid_han_control_word(bad):
    with pytest.raises(ValueError, match="16-Bit"):
        han_control_word(bad)


def test_silent_plan_and_readback_match_full_word():
    assert silent_word(0x8010, True) == 0x8012
    assert silent_word(0x8012, False) == 0x8010
    assert silent_word(3, True) == 3  # No write is needed.
    for action in (1, 4, 5):
        with pytest.raises(ValueError, match="Abtauen oder Heizen"):
            silent_word(action, True)
    target = f"{0x8012:016b}"
    assert cloud_readback_matches(HAN_CONTROL_CODE, target, row(0x8012))
    assert not cloud_readback_matches(HAN_CONTROL_CODE, target, row(2))
    assert not cloud_readback_matches(HAN_CONTROL_CODE, target, row(target, stale=True))


@pytest.mark.parametrize(("baseline", "enabled", "readback", "outcome"), [
    (row(0x8010), True, row(0x8012), "written"),
    (row(0x8012), False, row(0x8010), "written"),
    (row(0x8010), True, row(2), "unverified"),
    (row(3), True, None, "unchanged"),
    (None, True, None, "blocked"),
    (row("2"), True, None, "blocked"),
    (row(0, cached=True), True, None, "blocked"),
    (row(1), True, None, "blocked"),
    (row(4), True, None, "blocked"),
])
def test_serialized_silent_worker_reads_changes_at_most_once_and_verifies(
        monkeypatch, baseline, enabled, readback, outcome):
    calls, results, errors = [], [], []

    def read(self, device, codes):
        assert device == "device" and codes == [HAN_CONTROL_CODE]
        item = baseline if not calls else readback
        calls.append("read")
        return {"success": True, "error_code": "0", "objectResult": [item] if item else []}

    def post(self, endpoint, payload, *, relogin):
        assert endpoint == ENDPOINT_DEVICE_CONTROL_LANG and relogin is False
        calls.append(payload)
        return {"success": True, "error_code": "0"}

    monkeypatch.setattr(WarmLinkCloudApi, "get_data_by_code", read)
    monkeypatch.setattr(WarmLinkCloudApi, "post", post)
    monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
    worker = workers.WarmLinkCloudCommandWorker(
        "user", "", "device", HAN_CONTROL_CODE, "Ein" if enabled else "Aus",
        initial_token="token", dry_run=False, silent_enabled=enabled,
    )
    worker.result.connect(results.append)
    worker.error.connect(errors.append)
    worker.run()

    assert calls[0] == "read"
    if outcome == "blocked":
        assert len(calls) == 1 and errors and not results
        return
    assert not errors
    [result] = results
    if outcome == "unchanged":
        assert result["unchanged"] and len(calls) == 1
        return
    target = 0x8012 if enabled else 0x8010
    assert calls[1] == {"appId": "16", "param": [
        {"deviceCode": "device", "protocolCode": HAN_CONTROL_CODE, "value": f"{target:016b}"},
    ]}
    assert all(call == "read" for call in calls[2:])
    assert result["readback_verified"] is (outcome == "written")
