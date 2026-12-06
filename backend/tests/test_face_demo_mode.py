"""Chế độ trình diễn: ADMIN bật tạm thời để giảng viên thấy số đo thật, không sửa .env, không chạy lại máy chủ.

Số đo giúp kẻ tấn công mò điểm nên mặc định vẫn tắt. Bật phải: là ADMIN, nhập lại mật khẩu, có hạn giờ (tự tắt), có nhật ký; tắt thì không cần gì."""
import pytest

from app.config import settings
from app.db import query
from tests.test_api import PASSWORD, api, headers, keypair, make_user  # noqa: F401 (fixture)
from tests.test_ext_face import b64, enroll, faces, users  # noqa: F401 (fixture)

DEMO = "/biometric/face/demo"


@pytest.fixture
def quiet(faces, users, monkeypatch):
    monkeypatch.setattr(settings, "face_debug", False)
    admin, operator = users
    assert enroll(faces, admin).status_code == 201                           # OPERATOR đã đăng ký khuôn mặt "alice"
    return faces, admin, operator


def verify(api, who, image):
    return api.post("/biometric/face/verify", headers=who, json={"image_b64": b64(image)})


def turn_on(api, admin, minutes=30, password=PASSWORD):
    return api.post(DEMO, headers=admin, json={"password": password, "minutes": minutes})


def test_numbers_are_hidden_by_default(quiet):
    api, admin, operator = quiet
    assert api.get(DEMO, headers=admin).json() == {"on": False, "permanent": False, "seconds_left": 0}
    assert "score" not in verify(api, operator, "alice-2").json()
    assert "score" not in verify(api, operator, "mallory-1").json()


def test_admin_turns_it_on_and_every_verification_then_carries_its_numbers(quiet):
    api, admin, operator = quiet
    res = turn_on(api, admin, 5)
    assert res.status_code == 200 and res.json() == {"on": True, "permanent": False, "seconds_left": 300}
    ok, bad = verify(api, operator, "alice-2").json(), verify(api, operator, "mallory-1").json()
    assert ok["match"] is True and 0.363 < ok["score"] <= 1
    assert bad["match"] is False and bad["score"] < 0.363 and bad["reason"] == "face"


def test_it_switches_itself_off_when_the_time_is_up(quiet, clock):
    api, admin, operator = quiet
    turn_on(api, admin, 2)
    assert "score" in verify(api, operator, "alice-2").json()
    clock.advance(119)
    assert api.get(DEMO, headers=admin).json()["seconds_left"] == 1
    clock.advance(2)
    assert api.get(DEMO, headers=admin).json()["on"] is False
    assert "score" not in verify(api, operator, "alice-2").json()


def test_turning_it_on_needs_the_admin_password_and_a_sane_duration(quiet):
    api, admin, operator = quiet
    wrong = turn_on(api, admin, password="not-the-password-1")
    assert wrong.status_code in (401, 403)
    assert api.get(DEMO, headers=admin).json()["on"] is False                # sai mật khẩu thì không bật
    assert turn_on(api, admin, 0).status_code == 422
    assert turn_on(api, admin, 61).status_code == 422
    assert api.get(DEMO, headers=admin).json()["on"] is False


def test_only_an_admin_can_read_or_change_it(quiet):
    api, admin, operator = quiet
    customer = headers(api, "CUSTOMER", "0900000004")
    for who in (operator, customer):
        assert api.get(DEMO, headers=who).status_code == 403
        assert api.post(DEMO, headers=who, json={"password": PASSWORD}).status_code == 403
        assert api.delete(DEMO, headers=who).status_code == 403
    assert api.get(DEMO).status_code == 401 and api.delete(DEMO).status_code == 401
    assert api.get(DEMO, headers=admin).json()["on"] is False


def test_it_can_be_switched_off_at_once_without_a_password(quiet):
    api, admin, operator = quiet
    turn_on(api, admin)
    assert api.delete(DEMO, headers=admin).json() == {"on": False, "permanent": False, "seconds_left": 0}
    assert "score" not in verify(api, operator, "mallory-1").json()


def test_switching_on_and_off_is_written_to_the_audit_log(quiet):
    api, admin, operator = quiet
    turn_on(api, admin, 15)
    api.delete(DEMO, headers=admin)
    rows = query("SELECT action, detail FROM audit_log WHERE action LIKE 'face_demo%%' ORDER BY id")
    assert [(r["action"], r["detail"]) for r in rows] == [("face_demo_on", "15 min"), ("face_demo_off", None)]


def test_a_permanent_face_debug_is_reported_as_permanent(quiet, monkeypatch):
    api, admin, operator = quiet
    monkeypatch.setattr(settings, "face_debug", True)
    assert api.get(DEMO, headers=admin).json() == {"on": True, "permanent": True, "seconds_left": 0}


def test_the_route_does_not_swallow_the_delete_by_phone(quiet):
    api, admin, operator = quiet
    res = api.request("DELETE", "/biometric/face/0900000002", headers=admin, json={"password": PASSWORD})
    assert res.status_code == 200                                              # /demo không che mất DELETE /{phone}


def test_the_page_has_a_demo_switch_for_admin(api):
    html = api.get("/").text
    assert 'id="demo-card"' in html and "/biometric/face/demo" in html
