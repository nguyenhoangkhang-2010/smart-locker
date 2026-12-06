"""Cảnh báo lặp được gộp thành một dòng "×N" (GET /alerts/grouped) và đánh dấu đã xem cả nhóm một lần."""
from app.db import query
from app.services.alerts import raise_alert
from tests.fake_locker import FakeLocker
from tests.test_api import api, headers, keypair  # noqa: F401 (fixture)

LOCKER = "LOCKER-HCM-001"


def _raise(kv, type_="DEVICE_OFFLINE", comp=None, severity="medium", msg="Tủ mất kết nối", n=1):
    for i in range(n):
        raise_alert(kv, LOCKER, comp, type_, severity, msg if n == 1 else f"{msg} #{i}", dedup=False)


def test_thirteen_offline_alerts_become_one_row_with_a_count(api, bus, kv):
    FakeLocker(bus)
    _raise(kv, n=13)
    auth = headers(api, "OPERATOR")
    rows = api.get("/alerts/grouped", headers=auth).json()
    assert len(rows) == 1
    g = rows[0]
    assert (g["type"], g["count"], g["locker_id"], g["comp_no"], g["acknowledged"]) == ("DEVICE_OFFLINE", 13, LOCKER, None, False)
    assert g["message"].endswith("#12")                                    # nội dung và mức độ lấy từ lần MỚI nhất
    assert g["first_at"] <= g["last_at"]
    assert len(api.get("/alerts", headers=auth).json()) == 13              # bản ghi gốc vẫn đủ, chỉ cách xem là gộp


def test_different_type_or_compartment_stays_separate(api, bus, kv):
    FakeLocker(bus)
    _raise(kv, n=3)
    _raise(kv, "TAMPER", comp=2, severity="high", msg="Có người cạy ngăn 2")
    _raise(kv, "TAMPER", comp=3, severity="high", msg="Có người cạy ngăn 3", n=2)
    rows = api.get("/alerts/grouped", headers=headers(api, "OPERATOR")).json()
    assert sorted((r["type"], r["comp_no"], r["count"]) for r in rows) == [
        ("DEVICE_OFFLINE", None, 3), ("TAMPER", 2, 1), ("TAMPER", 3, 2)]


def test_a_group_is_split_by_acknowledged_so_new_repeats_reopen_it(api, bus, kv):
    FakeLocker(bus)
    _raise(kv, n=4)
    auth = headers(api, "OPERATOR")
    assert api.post("/alerts/ack-group", headers=auth, json={"type": "DEVICE_OFFLINE", "locker_id": LOCKER}).json() == {"acknowledged": 4}
    _raise(kv, n=2)                                                          # tủ rớt mạng lần nữa sau khi đã xem
    rows = api.get("/alerts/grouped", headers=auth).json()
    assert sorted((r["acknowledged"], r["count"]) for r in rows) == [(False, 2), (True, 4)]
    only_open = api.get("/alerts/grouped?acknowledged=false", headers=auth).json()
    assert [(r["count"], r["acknowledged"]) for r in only_open] == [(2, False)]


def test_ack_group_touches_only_its_own_group(api, bus, kv):
    FakeLocker(bus)
    _raise(kv, n=3)
    _raise(kv, "TAMPER", comp=2, severity="high", msg="Cạy ngăn 2", n=2)
    _raise(kv, "TAMPER", comp=3, severity="high", msg="Cạy ngăn 3")
    auth = headers(api, "OPERATOR")
    assert api.post("/alerts/ack-group", headers=auth, json={"type": "TAMPER", "locker_id": LOCKER, "comp_no": 2}).json() == {"acknowledged": 2}
    left = {(r["type"], r["comp_no"]) for r in query("SELECT type, comp_no FROM alerts WHERE acknowledged = false")}
    assert left == {("DEVICE_OFFLINE", None), ("TAMPER", 3)}
    assert api.post("/alerts/ack-group", headers=auth, json={"type": "TAMPER", "locker_id": LOCKER, "comp_no": 2}).status_code == 404   # không còn gì để xem


def test_grouped_alerts_need_a_login_and_a_dashboard_role(api, bus, kv):
    FakeLocker(bus)
    _raise(kv)
    assert api.get("/alerts/grouped").status_code == 401
    assert api.post("/alerts/ack-group", json={"type": "DEVICE_OFFLINE"}).status_code == 401
    shipper = headers(api, "CUSTOMER", "0933000001")
    assert api.get("/alerts/grouped", headers=shipper).status_code == 403
    assert api.post("/alerts/ack-group", headers=shipper, json={"type": "DEVICE_OFFLINE", "locker_id": LOCKER}).status_code == 403
    assert query("SELECT count(*) AS n FROM alerts WHERE acknowledged")[0]["n"] == 0


def test_the_page_reads_the_grouped_endpoint_and_shows_the_count(api):
    html = api.get("/").text
    assert "/alerts/grouped?" in html and "/alerts/ack-group" in html
    assert "`×${g.count}`" in html                                           # dòng gộp ghi rõ số lần
    assert 'api(`/alerts?limit' not in html                                  # không còn đọc danh sách thô
