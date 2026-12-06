"""Mở khẩn cấp từ dashboard: tủ trả lời "đã nhận" thì dashboard được báo (trước đây bấm xong im lặng, phải nhìn Serial);
tủ từ chối thì báo lý do; chỉ báo lệnh mở, không báo mọi lệnh đồng bộ; dashboard của người khác không bị làm phiền."""
import json
import re

import pytest

from app import state
from app.db import query
from app.services.effects import Command
from tests.test_api import api, headers, keypair  # noqa: F401 (fixture)

LOCKER = "LOCKER-HCM-001"


@pytest.fixture
def heard(monkeypatch):
    """Danh sách các tin mà dashboard (WebSocket) nhận được."""
    got = []
    monkeypatch.setattr(state, "listeners", [got.append])
    return got


def reply(cloud, rid, body, locker=LOCKER):
    payload = body if isinstance(body, bytes) else json.dumps(body).encode()
    cloud.on_rpc_response(f"v1/devices/{locker}/rpc/response/{rid}", payload)


def rpc_results(heard):
    return [m for m in heard if m.get("type") == "rpc_result"]


def test_when_the_locker_accepts_an_open_command_the_dashboard_is_told(cloud, heard):
    rid = cloud.send(Command(LOCKER, "open", {"comp": 3, "reason": "remote"}))
    reply(cloud, rid, {"ok": True})
    assert rpc_results(heard) == [{"type": "rpc_result", "locker_id": LOCKER, "method": "open", "comp": 3, "reason": "remote",
                                   "ok": True, "error": None}]


def test_when_the_locker_refuses_the_dashboard_gets_the_reason_and_staff_get_an_alert(cloud, heard):
    rid = cloud.send(Command(LOCKER, "open", {"comp": 3, "reason": "remote"}))
    reply(cloud, rid, {"ok": False, "error": "BAD_COMP"})
    [msg] = rpc_results(heard)
    assert msg["ok"] is False and msg["error"] == "BAD_COMP" and msg["comp"] == 3
    assert [a["type"] for a in query("SELECT type FROM alerts")] == ["COMMAND_FAILED"]              # hành vi cũ vẫn giữ


def test_sync_commands_do_not_spam_the_dashboard(cloud, heard):
    for method, params in (("sync_otp", {"comp": 1, "hash": "00", "salt": "00", "expires": 1}), ("ack", {"seq": 5}),
                           ("sync_parcel", {"hash": "00", "salt": "00", "size": "M", "expires": 1})):
        reply(cloud, cloud.send(Command(LOCKER, method, params)), {"ok": True})
    assert rpc_results(heard) == []


def test_a_reply_nobody_asked_for_is_ignored(cloud, heard):
    reply(cloud, 999, {"ok": True})                                                                  # không có lệnh nào đang chờ
    rid = cloud.send(Command(LOCKER, "open", {"comp": 2, "reason": "remote"}))
    reply(cloud, rid, {"ok": True}, locker="LOCKER-KHAC")                                           # đúng số thứ tự nhưng sai tủ
    assert rpc_results(heard) == []


def test_a_reply_is_reported_once_even_if_the_broker_delivers_it_twice(cloud, heard):
    rid = cloud.send(Command(LOCKER, "open", {"comp": 4, "reason": "remote"}))
    reply(cloud, rid, {"ok": True})
    reply(cloud, rid, {"ok": True})
    assert len(rpc_results(heard)) == 1


@pytest.mark.parametrize("junk", [b"not json", b"", b"[1, 2]", b"null", b"\xff\xfe"])
def test_a_garbled_reply_never_breaks_the_bridge(cloud, heard, junk):
    rid = cloud.send(Command(LOCKER, "open", {"comp": 3, "reason": "remote"}))
    reply(cloud, rid, junk)
    assert rpc_results(heard) == []


def test_the_whole_path_from_the_open_button_to_the_dashboard_message(api, cloud, heard):
    """Bấm Mở khẩn cấp (API) -> lệnh xuống tủ -> tủ trả lời -> dashboard nhận tin đúng ngăn."""
    admin = headers(api, "ADMIN", "0900000001")
    res = api.post(f"/lockers/{LOCKER}/compartments/5/open", headers=admin)
    assert res.status_code == 200 and res.json()["sent"] is True
    reply(cloud, res.json()["rid"], {"ok": True})
    [msg] = rpc_results(heard)
    assert (msg["locker_id"], msg["comp"], msg["reason"], msg["ok"]) == (LOCKER, 5, "remote", True)


def test_the_message_carries_nothing_secret(cloud, heard):
    rid = cloud.send(Command(LOCKER, "open", {"comp": 3, "reason": "remote"}))
    reply(cloud, rid, {"ok": True, "debug": "bí mật", "token": "x"})
    assert set(rpc_results(heard)[0]) == {"type", "locker_id", "method", "comp", "reason", "ok", "error"}


def test_the_dashboard_waits_for_the_reply_only_for_the_button_that_was_pressed(api):
    page = api.get("/").text
    assert "if (r.locker_online) expectOpenResult(state.locker, comp);" in page                    # không chờ nếu tủ offline
    assert 'if (m.type === "rpc_result") { onRpcResult(m); return; }' in page                       # không tải lại cả dashboard vì tin này
    assert "if (m.method !== \"open\" || !openWaits.has(key)) return;" in page                      # dashboard khác không bị báo
    assert "Chưa thấy tủ trả lời lệnh mở ngăn" in page and "}, 12000)" in page                      # im lặng quá 12 giây thì nói rõ
    assert re.search(r"function stopLive\(\) \{ clearOpenWaits\(\);", page)                         # đăng xuất thì hủy chờ
