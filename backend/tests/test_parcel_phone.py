"""Số điện thoại người nhận phải đúng định dạng khi tạo đơn: OTP gửi theo số này, gõ nhầm thì OTP tới người lạ,
và đơn không hiện ở tài khoản của người nhận. (Lỗi đã gặp: số 12 chữ số vẫn tạo được đơn và xếp hàng gửi OTP.)"""
import pytest

from app.db import query
from tests.test_api import api, headers, keypair, make_user  # noqa: F401 (fixture)


def create(api, who, phone, **extra):
    return api.post("/parcels", headers=who, json={"parcel_id": "7890", "recipient_phone": phone, "size_code": "M", **extra})


@pytest.fixture
def shipper(api):
    return headers(api, "SHIPPER", "0900000003")


def parcels():
    return query("SELECT parcel_id, recipient_phone FROM parcels")


@pytest.mark.parametrize("phone", [
    "090000000102",             # 12 chữ số (ca có thật trong dữ liệu)
    "09000000",                 # thiếu số
    "091235271",                # 9 chữ số
    "1912352719",               # không bắt đầu bằng 0
    "+84912352719",             # dạng quốc tế: chưa hỗ trợ
    "091235271a", "abcdefghij", "09123 5271",
    "٠٩١٢٣٥٢٧١٩", "0٩١٢٣٥٢٧١٩",   # chữ số Ả Rập (kể cả sau số 0 ASCII): \d của Python nhận nhưng không phải số điện thoại
    "", "   ",
])
def test_a_badly_shaped_phone_is_refused_and_nothing_is_created(api, shipper, phone):
    res = create(api, shipper, phone)
    assert res.status_code == 422 and res.json()["detail"]["error"] == "BAD_PHONE"
    assert parcels() == []
    assert query("SELECT count(*) AS n FROM sms_outbox")[0]["n"] == 0


@pytest.mark.parametrize("typed", ["0912352719", " 0912352719 ", "0912 352 719", "0912.352.719", "0912-352-719"])
def test_separators_are_tolerated_and_the_stored_number_is_clean(api, shipper, typed):
    assert create(api, shipper, typed).status_code == 201
    assert parcels() == [{"parcel_id": "7890", "recipient_phone": "0912352719"}]


def test_a_spaced_number_still_reaches_the_recipients_own_account(api, shipper):
    """Đây là lý do phải chuẩn hóa trước khi lưu: tài khoản người nhận nối với đơn bằng đúng chuỗi số."""
    make_user("CUSTOMER", "0912352719")
    assert create(api, shipper, "0912 352 719").status_code == 201
    mine = api.get("/my/parcels", headers=headers(api, "CUSTOMER", "0912352719")).json()
    assert [p["parcel_id"] for p in mine] == ["7890"]


def test_the_phone_is_checked_before_the_face_requirement(api, shipper):
    res = create(api, shipper, "090000000102", require_face=True)
    assert res.status_code == 422 and res.json()["detail"]["error"] == "BAD_PHONE"


def test_the_admin_who_creates_parcels_gets_the_same_check(api):
    res = create(api, headers(api, "ADMIN", "0900000001"), "12345")
    assert res.status_code == 422 and res.json()["detail"]["error"] == "BAD_PHONE"


def test_a_good_number_without_an_account_is_still_accepted(api, shipper):
    """Người nhận không cần tài khoản để nhận hàng thường (OTP qua keypad), nên không được từ chối vì chưa có tài khoản."""
    assert create(api, shipper, "0961237948").status_code == 201


def test_the_forms_only_take_ten_digits_and_explain_the_error(api):
    page = api.get("/").text
    for field in ("mn-phone", "pf-phone"):
        start = page.index(f'id="{field}"')
        tag = page[start: page.index(">", start)]
        assert 'pattern="0[0-9]{9}"' in tag and 'maxlength="10"' in tag and 'inputmode="tel"' in tag, field
    assert 'd.error === "BAD_PHONE"' in page
