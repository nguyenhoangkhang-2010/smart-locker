"""Đồng hồ tủ chậm (Wokwi chạy dưới tốc độ thật, tủ chưa có NTP) không được làm đơn "gửi vào tủ" sớm hơn lúc tạo đơn,
hay "đã lấy" sớm hơn lúc gửi. Sự kiện gửi lại sau khi mất mạng vẫn giữ giờ thật của tủ."""
from datetime import datetime, timedelta, timezone

from app.db import query
from app.services import parcels
from tests.test_api import api, headers, keypair  # noqa: F401 (fixture)

LOCKER = "LOCKER-HCM-001"


def now():
    return datetime.now(timezone.utc)


def order(api, pid, created_ago=timedelta(0)):
    shipper = headers(api, "SHIPPER", "0900000003")
    assert api.post("/parcels", json={"parcel_id": pid, "recipient_phone": "0900000004", "locker_id": LOCKER}, headers=shipper).status_code == 201
    if created_ago:
        query("UPDATE parcels SET created_at = %s WHERE parcel_id = %s", (now() - created_ago, pid))
    return parcels.request_deposit(LOCKER, pid)


def times(pid):
    r = query("SELECT created_at, deposited_at, picked_at FROM parcels WHERE parcel_id = %s", (pid,))[0]
    return r["created_at"], r["deposited_at"], r["picked_at"]


def test_a_deposit_stamped_before_the_order_existed_uses_server_time(api, cloud, bus, kv):
    comp = order(api, "7001")
    parcels.on_deposit_done(LOCKER, comp, "7001", now() - timedelta(hours=1), kv=kv)      # tủ chậm 1 giờ
    created, deposited, _ = times("7001")
    assert deposited >= created and abs(deposited - now()) < timedelta(minutes=1)


def test_a_late_synced_offline_deposit_keeps_the_real_time(api, cloud, bus, kv):
    comp = order(api, "7002", created_ago=timedelta(hours=3))
    real = now() - timedelta(hours=1)                                                           # bỏ hàng lúc 1 giờ trước, nhận trễ
    parcels.on_deposit_done(LOCKER, comp, "7002", real, kv=kv)
    assert abs(times("7002")[1] - real) < timedelta(seconds=1)


def test_a_pickup_stamped_before_the_deposit_uses_server_time(api, cloud, bus, kv):
    comp = order(api, "7003")
    parcels.on_deposit_done(LOCKER, comp, "7003", now() - timedelta(hours=1), kv=kv)      # giờ gửi bị đưa về giờ máy chủ
    parcels.on_pickup_done(kv, LOCKER, comp, now() - timedelta(minutes=50))               # tủ vẫn chậm
    _, deposited, picked = times("7003")
    assert picked >= deposited and abs(picked - now()) < timedelta(minutes=1)


def test_a_pickup_after_the_deposit_keeps_its_time(api, cloud, bus, kv):
    comp = order(api, "7004", created_ago=timedelta(hours=5))
    parcels.on_deposit_done(LOCKER, comp, "7004", now() - timedelta(hours=3), kv=kv)
    real = now() - timedelta(hours=2)
    parcels.on_pickup_done(kv, LOCKER, comp, real)
    assert abs(times("7004")[2] - real) < timedelta(seconds=1)
