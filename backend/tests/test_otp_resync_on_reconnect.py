"""Tủ nối lại (khởi động lại, mất bộ nhớ) thì được đẩy lại bản băm OTP của hàng đang nằm trong tủ,
để người nhận vẫn lấy được khi mất mạng. Trước đây sync_otp chỉ gửi một lần lúc bỏ hàng."""
import re

from app.db import query
from app.proto import locker_pb2 as pb
from app.services import lockers, parcels
from tests.fake_locker import FakeLocker

LOCKER = "LOCKER-HCM-001"
ATTRS = f"v1/devices/{LOCKER}/attributes"


def deposit(locker, pid, phone="0901234567", **cols):
    parcels.create_parcel(pid, phone, "M")
    for col, value in cols.items():
        query(f"UPDATE parcels SET {col} = %s WHERE parcel_id = %s", (value, pid))
    comp = locker.ask("deposit_request", parcel_id=pid)["comp"]
    locker.event(pb.DEPOSIT, comp, pid)
    body = query("SELECT body FROM sms_outbox WHERE parcel_id = %s", (pid,))[0]["body"]
    return comp, re.search(r"Ma lay hang: (\d{6})", body).group(1)


def reboot(bus, locker):
    locker.otps.clear()                                     # tủ mất bộ nhớ: bản băm đã đồng bộ không còn
    bus.publish(ATTRS, '{"online":false}')                  # LWT khi tủ rớt
    bus.publish(ATTRS, '{"online":true,"fw":"1.0.0"}')      # tủ nối lại


def sync_otps():
    return {c.params["comp"]: c.params for c in lockers.sync_commands(LOCKER) if c.method == "sync_otp"}


def test_a_rebooted_locker_gets_its_otp_hashes_back_and_can_open_offline(cloud, bus):
    locker = FakeLocker(bus)
    comp, code = deposit(locker, "8001")
    assert locker.check_otp_offline(comp, code)
    reboot(bus, locker)
    assert comp in locker.otps and locker.check_otp_offline(comp, code)
    assert not locker.check_otp_offline(comp, "000000" if code != "000000" else "111111")


def test_every_parcel_in_the_locker_is_resent_with_its_own_hash_and_expiry(cloud, bus):
    locker = FakeLocker(bus)
    c1, _ = deposit(locker, "8002")
    c2, _ = deposit(locker, "8003", "0912345678")
    sent = sync_otps()
    assert set(sent) == {c1, c2}
    for pid, comp in (("8002", c1), ("8003", c2)):
        row = query("SELECT otp_hash, otp_salt, otp_expires_at FROM parcels WHERE parcel_id = %s", (pid,))[0]
        assert (sent[comp]["hash"], sent[comp]["salt"]) == (row["otp_hash"], row["otp_salt"])
        assert sent[comp]["expires"] == int(row["otp_expires_at"].timestamp())


def test_resending_twice_changes_nothing(cloud, bus):
    locker = FakeLocker(bus)
    comp, code = deposit(locker, "8004")
    reboot(bus, locker)
    first = dict(locker.otps)
    reboot(bus, locker)
    assert locker.otps == first and locker.check_otp_offline(comp, code)


def test_high_value_parcels_never_get_their_hash_pushed_to_the_locker(cloud, bus):
    locker = FakeLocker(bus)
    deposit(locker, "8005", require_face=True)
    assert sync_otps() == {}
    reboot(bus, locker)
    assert locker.otps == {}                                # mở bằng OTP khi offline sẽ bỏ qua khuôn mặt


def test_collected_expired_and_not_yet_deposited_parcels_are_not_resent(cloud, bus):
    locker = FakeLocker(bus)
    deposit(locker, "8006")
    deposit(locker, "8007", "0912345678")
    parcels.create_parcel("8008", "0923456789", "M")        # chưa bỏ vào tủ
    assert len(sync_otps()) == 2
    query("UPDATE parcels SET status = 'PICKED' WHERE parcel_id = '8006'")
    assert len(sync_otps()) == 1
    query("UPDATE parcels SET otp_expires_at = now() - interval '1 minute' WHERE parcel_id = '8007'")
    assert sync_otps() == {}


def test_other_lockers_hashes_are_not_sent_to_this_one(cloud, bus):
    locker = FakeLocker(bus)
    deposit(locker, "8009")
    lockers.register_locker("LOCKER-OTHER-9", "Tu khac")
    assert [c for c in lockers.sync_commands("LOCKER-OTHER-9") if c.method == "sync_otp"] == []
