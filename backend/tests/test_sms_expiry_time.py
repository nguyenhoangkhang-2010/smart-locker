"""Tin nhắn OTP ghi hạn theo GIỜ ĐỊA PHƯƠNG: ghi UTC thì người đọc (UTC+7) tưởng hạn ngắn hơn 72 giờ thật."""
import re
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.db import query
from app.services import parcels
from tests.test_api import api, headers, keypair  # noqa: F401 (fixture)

LOCKER = "LOCKER-HCM-001"


def deposit(api, pid="9001"):
    shipper = headers(api, "SHIPPER", "0900000003")
    assert api.post("/parcels", json={"parcel_id": pid, "recipient_phone": "0900000004", "locker_id": LOCKER}, headers=shipper).status_code == 201
    comp = parcels.request_deposit(LOCKER, pid)
    parcels.on_deposit_done(LOCKER, comp, pid, datetime.now(timezone.utc))
    expires = query("SELECT otp_expires_at FROM parcels WHERE parcel_id = %s", (pid,))[0]["otp_expires_at"]
    body = query("SELECT body FROM sms_outbox WHERE parcel_id = %s", (pid,))[0]["body"]
    return expires, body


def shown(body):
    m = re.search(r"het han (\d\d)/(\d\d) (\d\d):(\d\d)\)", body)
    assert m, body
    return tuple(int(x) for x in m.groups())


def test_the_expiry_in_the_sms_is_local_time_and_72_hours_after_deposit(api, cloud, bus):
    expires, body = deposit(api)
    assert "UTC" not in body
    local = expires.astimezone(timezone(timedelta(hours=7)))
    assert shown(body) == (local.day, local.month, local.hour, local.minute)
    assert abs((expires - datetime.now(timezone.utc)) - timedelta(hours=72)) < timedelta(minutes=2)


def test_the_offset_is_configurable(api, cloud, bus, monkeypatch):
    monkeypatch.setattr(settings, "local_utc_offset_hours", 0)
    expires, body = deposit(api)
    utc = expires.astimezone(timezone.utc)                                             # DB trả giờ theo múi giờ của phiên, quy về UTC để so
    assert shown(body) == (utc.day, utc.month, utc.hour, utc.minute)
