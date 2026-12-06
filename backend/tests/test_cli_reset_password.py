"""Quên mật khẩu ADMIN và không còn ADMIN nào khác: đặt lại từ dòng lệnh. Cùng yêu cầu mật khẩu như trên web, thu hồi phiên cũ,
xóa khóa đăng nhập sai, có nhật ký; mật khẩu không bao giờ nằm trong tham số dòng lệnh."""
import sys

import pytest

from app import cli
from app.db import query
from tests.test_api import PASSWORD, api, keypair, login, make_user  # noqa: F401 (fixture)

NEW = "mat-khau-moi-9x7"


def can_login(api, phone, password):
    return api.post("/auth/login", json={"phone": phone, "password": password}).status_code


def run_cli(monkeypatch, *argv, answers=()):
    monkeypatch.setattr(sys, "argv", ["cli", *argv])
    it = iter(answers)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(it))
    cli.main()


@pytest.fixture
def admin(api):
    make_user("ADMIN", "0900000001")
    return "0900000001"


def test_the_new_password_works_and_the_old_one_does_not(api, admin):
    assert cli.reset_user_password(admin, NEW) == "ADMIN"
    assert can_login(api, admin, NEW) == 200
    assert can_login(api, admin, PASSWORD) == 401


def test_every_older_session_dies_at_once(api, admin):
    old = login(api, admin)
    before = {"Authorization": "Bearer " + old["access_token"]}
    assert api.get("/lockers", headers=before).status_code == 200
    cli.reset_user_password(admin, NEW)
    res = api.get("/lockers", headers=before)
    assert res.status_code == 401 and res.json()["detail"] == "session revoked"
    assert api.post("/auth/refresh", json={"refresh_token": old["refresh_token"]}).status_code == 401


def test_a_locked_out_account_can_log_in_again_after_the_reset(api, admin):
    for _ in range(5):
        can_login(api, admin, "sai-mat-khau")
    assert can_login(api, admin, PASSWORD) == 429                       # đang bị khóa
    cli.reset_user_password(admin, NEW)
    assert can_login(api, admin, NEW) == 200


@pytest.mark.parametrize("weak", ["short", "12345678", "0900000001", "x0900000001x", "aaaaaaaa", "password", "qwertyuiop"])
def test_a_weak_password_is_refused_and_nothing_changes(api, admin, weak):
    with pytest.raises(ValueError):
        cli.reset_user_password(admin, weak)
    assert can_login(api, admin, PASSWORD) == 200
    assert query("SELECT count(*) AS n FROM audit_log WHERE action = 'password_reset_cli'")[0]["n"] == 0


def test_an_unknown_or_disabled_account_is_refused(api, admin):
    with pytest.raises(ValueError):
        cli.reset_user_password("0999999999", NEW)
    query("UPDATE users SET active = false WHERE phone = %s", (admin,))
    with pytest.raises(ValueError):
        cli.reset_user_password(admin, NEW)
    query("UPDATE users SET active = true WHERE phone = %s", (admin,))
    assert can_login(api, admin, PASSWORD) == 200


def test_only_the_named_account_changes(api, admin):
    make_user("OPERATOR", "0900000002")
    cli.reset_user_password(admin, NEW)
    assert can_login(api, "0900000002", PASSWORD) == 200


def test_the_reset_is_recorded_without_the_password(api, admin):
    cli.reset_user_password(admin, NEW)
    rows = query("SELECT user_id, action, detail FROM audit_log WHERE action = 'password_reset_cli'")
    assert len(rows) == 1 and rows[0]["detail"] == admin and rows[0]["user_id"] is None
    assert NEW not in str(query("SELECT * FROM audit_log"))


def test_the_command_asks_for_the_password_twice_and_prints_no_secret(api, admin, monkeypatch, capsys):
    run_cli(monkeypatch, "reset-password", "--phone", admin, answers=[NEW, NEW])
    out = capsys.readouterr()
    assert "đã đặt lại mật khẩu cho ADMIN" in out.out and NEW not in out.out + out.err
    assert can_login(api, admin, NEW) == 200


def test_two_different_entries_change_nothing(api, admin, monkeypatch):
    with pytest.raises(SystemExit) as stop:
        run_cli(monkeypatch, "reset-password", "--phone", admin, answers=[NEW, NEW + "x"])
    assert "không khớp" in str(stop.value)
    assert can_login(api, admin, PASSWORD) == 200


def test_a_weak_entry_through_the_command_exits_with_the_reason(api, admin, monkeypatch):
    with pytest.raises(SystemExit) as stop:
        run_cli(monkeypatch, "reset-password", "--phone", admin, answers=["12345678", "12345678"])
    assert "too weak" in str(stop.value)
    assert can_login(api, admin, PASSWORD) == 200


def test_there_is_no_way_to_pass_the_password_on_the_command_line(api, admin, monkeypatch):
    """Tham số dòng lệnh nằm trong lịch sử shell và danh sách tiến trình: lệnh chỉ nhận --phone."""
    with pytest.raises(SystemExit) as stop:
        run_cli(monkeypatch, "reset-password", "--phone", admin, "--password", NEW)
    assert stop.value.code == 2
    assert can_login(api, admin, PASSWORD) == 200
