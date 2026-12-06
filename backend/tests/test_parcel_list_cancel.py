"""ADMIN tra lại mọi đơn (kể cả đơn chưa bỏ vào tủ, để tìm mã đơn đã quên) và hủy được đơn chưa bỏ vào tủ."""
import pytest

from app import otp as otp_lib
from app.db import query
from app.services import parcels
from tests.fake_locker import FakeLocker
from tests.test_api import api, headers, keypair  # noqa: F401 (fixture)

LOCKER = "LOCKER-HCM-001"


def create(api, who, pid, phone="0726319125", locker=LOCKER):
    return api.post("/parcels", headers=who, json={"parcel_id": pid, "recipient_phone": phone, "locker_id": locker})


def status_of(pid):
    return query("SELECT status FROM parcels WHERE parcel_id = %s", (pid,))[0]["status"]


def test_admin_lists_every_order_including_ones_not_yet_in_a_locker(api, cloud, bus):
    admin, shipper = headers(api, "ADMIN", "0900000001"), headers(api, "SHIPPER", "0900000003")
    headers(api, "CUSTOMER", "0900000004")
    assert create(api, admin, "111", "0726319125").status_code == 201                  # số chưa có tài khoản
    assert create(api, shipper, "222", "0900000004").status_code == 201               # số có tài khoản
    rows = {r["parcel_id"]: r for r in api.get("/parcels", headers=admin).json()}
    assert set(rows) == {"111", "222"}
    assert rows["111"]["status"] == "CREATED" and rows["111"]["recipient_phone"] == "0726319125"
    assert (rows["111"]["recipient_has_account"], rows["111"]["created_by_role"]) == (False, "ADMIN")
    assert (rows["222"]["recipient_has_account"], rows["222"]["created_by_role"]) == (True, "SHIPPER")
    assert [r["parcel_id"] for r in api.get("/parcels?status=CREATED", headers=admin).json()] == ["222", "111"]
    assert api.get("/parcels?status=PICKED", headers=admin).json() == []


def test_an_operator_sees_the_orders_but_only_a_masked_phone(api, cloud, bus):
    admin, operator = headers(api, "ADMIN", "0900000001"), headers(api, "OPERATOR", "0900000002")
    create(api, admin, "111", "0726319125")
    row = api.get("/parcels", headers=operator).json()[0]
    assert row["recipient_phone"] == "072****125" and "0726319125" not in str(row)
    assert api.get("/parcels", headers=admin).json()[0]["recipient_phone"] == "0726319125"


def test_shippers_customers_and_visitors_cannot_list_every_order(api, cloud, bus):
    assert api.get("/parcels").status_code == 401
    for role, phone in (("SHIPPER", "0900000003"), ("CUSTOMER", "0900000004")):
        assert api.get("/parcels", headers=headers(api, role, phone)).status_code == 403


def test_cancelling_an_order_closes_it_audits_it_and_recalls_it_from_the_locker(api, cloud, bus):
    locker = FakeLocker(bus)
    admin, shipper = headers(api, "ADMIN", "0900000001"), headers(api, "SHIPPER", "0900000003")
    create(api, shipper, "222", "0900000004")
    salt = query("SELECT offline_salt FROM parcels WHERE parcel_id = '222'")[0]["offline_salt"]
    digest = otp_lib.hash_parcel("222", salt)
    assert digest in locker.parcels                                                    # tủ đang giữ bản băm để nhận hàng offline

    res = api.post("/parcels/222/cancel", headers=admin)
    assert res.status_code == 200 and res.json() == {"parcel_id": "222", "status": "EXPIRED"}
    assert status_of("222") == "EXPIRED" and digest not in locker.parcels              # tủ không còn nhận mã này
    assert [(r["action"], r["detail"]) for r in query("SELECT action, detail FROM audit_log WHERE action = 'cancel_parcel'")] == [("cancel_parcel", "222")]
    with pytest.raises(parcels.DepositError) as err:
        parcels.request_deposit(LOCKER, "222")                                         # bỏ hàng bằng mã đã hủy thì bị từ chối
    assert str(err.value) == "UNKNOWN_PARCEL"
    assert api.post("/parcels/222/cancel", headers=admin).status_code == 409           # hủy hai lần
    assert create(api, admin, "222").status_code == 409                                # mã đã dùng, không dùng lại được


def test_an_order_already_in_the_locker_cannot_be_cancelled(api, cloud, bus):
    admin = headers(api, "ADMIN", "0900000001")
    create(api, admin, "333")
    query("UPDATE parcels SET status = 'DEPOSITED' WHERE parcel_id = '333'")
    res = api.post("/parcels/333/cancel", headers=admin)
    assert res.status_code == 409 and res.json()["detail"]["error"] == "NOT_CANCELLABLE" and res.json()["detail"]["status"] == "DEPOSITED"
    assert status_of("333") == "DEPOSITED"
    assert api.post("/parcels/999999/cancel", headers=admin).status_code == 404


def test_a_shipper_cancels_only_their_own_orders(api, cloud, bus):
    mine, other = headers(api, "SHIPPER", "0900000003"), headers(api, "SHIPPER", "0900000013")
    create(api, mine, "444")
    create(api, other, "555")
    assert api.post("/parcels/555/cancel", headers=mine).status_code == 404            # đơn người khác: như không tồn tại
    assert status_of("555") == "CREATED"
    assert api.post("/parcels/444/cancel", headers=mine).status_code == 200
    assert status_of("444") == "EXPIRED"


def test_operators_customers_and_visitors_cannot_cancel(api, cloud, bus):
    admin = headers(api, "ADMIN", "0900000001")
    create(api, admin, "666")
    assert api.post("/parcels/666/cancel").status_code == 401
    for role, phone in (("OPERATOR", "0900000002"), ("CUSTOMER", "0900000004")):
        assert api.post("/parcels/666/cancel", headers=headers(api, role, phone)).status_code == 403
    assert status_of("666") == "CREATED"


def test_the_admin_page_has_the_orders_card_with_a_cancel_button(api):
    html = api.get("/").text
    assert 'id="orders-card"' in html and 'id="orders-status"' in html
    assert "/parcels?limit=200" in html and "/cancel" in html and "chưa có tài khoản" in html
    assert 'onclick: () => cancelOrder(p)' in html
    assert "p.recipient_has_account === false" in html                                   # thiếu trường (backend cũ) không được hiện nhãn "chưa có tài khoản"


def test_a_deactivated_recipient_account_counts_as_no_account(api, cloud, bus):
    admin = headers(api, "ADMIN", "0900000001")
    headers(api, "CUSTOMER", "0900000004")
    create(api, admin, "777", "0900000004")
    assert api.get("/parcels", headers=admin).json()[0]["recipient_has_account"] is True
    query("UPDATE users SET active = false WHERE phone = '0900000004'")
    assert api.get("/parcels", headers=admin).json()[0]["recipient_has_account"] is False      # tài khoản bị khóa không nhận được đơn
