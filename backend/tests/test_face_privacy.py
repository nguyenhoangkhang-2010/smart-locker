"""Phản hồi xác minh khuôn mặt không được để kẻ tấn công mò theo điểm số: trình duyệt không bao giờ nhận độ giống, độ lệch quay mặt, ngưỡng.
Mặc định thất bại kèm một mã thô "face" (sai khuôn mặt) hoặc "turn" (khuôn mặt đúng, chưa qua bước quay mặt) để người dùng biết sửa gì;
FACE_EXPLAIN=false thì mọi kiểu thất bại chỉ là {"match": false}. Số đo vẫn được ghi ở phía máy chủ. FACE_DEBUG=true (demo, hiệu chỉnh) mới gửi số đo."""
import json

import pytest

from app.config import settings
from app.db import query
from tests.test_api import PASSWORD, api, headers, keypair, make_user  # noqa: F401 (fixture)
from tests.test_ext_face import b64, enroll, faces, users  # noqa: F401 (fixture)
from tests.test_ext_face_liveness import challenge, pick, verify  # noqa: F401

FORBIDDEN = ("score", "delta", "needed", "min_delta", "same_person", "yaw", "threshold", "0.363", "0,363")      # (mã lỗi LIVENESS_FAILED thì được nêu)


@pytest.fixture
def quiet(faces, users, monkeypatch):
    """Chế độ mặc định của bản triển khai thật: FACE_DEBUG tắt. OPERATOR đã đăng ký khuôn mặt \"alice\"."""
    monkeypatch.setattr(settings, "face_debug", False)
    admin, operator = users
    assert enroll(faces, admin).status_code == 201
    return faces, operator


@pytest.fixture
def quiet_live(quiet, monkeypatch):
    monkeypatch.setattr(settings, "face_liveness", True)
    return quiet


def plain_verify(api, who, image):
    return api.post("/biometric/face/verify", headers=who, json={"image_b64": b64(image)})


def assert_no_numbers(res):
    text = res.text.lower()
    for word in FORBIDDEN:
        assert word not in text, f"phản hồi lộ '{word}': {res.text}"


# ===================================================================== trình duyệt không thấy số đo
def test_a_match_tells_the_browser_nothing_but_the_verdict_and_the_window(quiet):
    api, operator = quiet
    res = plain_verify(api, operator, "alice-2")
    assert res.status_code == 200 and res.json() == {"match": True, "valid_for_seconds": 120}
    assert_no_numbers(res)


def test_a_mismatch_says_wrong_face_and_nothing_numeric(quiet):
    api, operator = quiet
    res = plain_verify(api, operator, "mallory-1")
    assert res.status_code == 200 and res.json() == {"match": False, "reason": "face"}
    assert_no_numbers(res)


def test_with_explain_off_a_mismatch_is_a_bare_false(quiet, monkeypatch):
    api, operator = quiet
    monkeypatch.setattr(settings, "face_explain", False)
    res = plain_verify(api, operator, "mallory-1")
    assert res.json() == {"match": False}


def test_with_explain_off_every_kind_of_failure_gets_the_same_answer_so_there_is_no_oracle(quiet_live, monkeypatch):
    """Chế độ nghiêm ngặt (FACE_EXPLAIN=false): sai người, đúng người nhưng quay sai hướng, ảnh tĩnh, đổi mặt giữa chừng đều chỉ là
    {"match": false}. Nếu khác nhau, kẻ tấn công biết mặt đã đúng mà chỉ thiếu bước quay."""
    api, operator = quiet_live
    monkeypatch.setattr(settings, "face_explain", False)
    answers = []
    chal = challenge(api, operator)
    answers.append(verify(api, operator, neutral="mallory-1", turns=[pick(chal).replace("alice", "mallory")], chal=chal)[0])      # sai người
    chal = challenge(api, operator)
    answers.append(verify(api, operator, turns=[pick(chal, right_yaw="+0.35", left_yaw="-0.35")], chal=chal)[0])                  # quay sai hướng
    answers.append(verify(api, operator, neutral="alice-1", turns=["alice-1"])[0])                                                # ảnh tĩnh
    chal = challenge(api, operator)
    answers.append(verify(api, operator, turns=[pick(chal).replace("alice", "mallory")], chal=chal)[0])                           # đổi mặt giữa chừng
    assert [r.json() for r in answers] == [{"match": False}] * 4
    for r in answers:
        assert_no_numbers(r)


def test_explain_separates_the_wrong_face_from_a_missed_turn_without_any_number(quiet_live):
    """Lỗi người dùng gặp: tài khoản có mẫu của người khác chỉ nhận "Không xác minh được", không biết là sai mặt hay quay chưa đạt."""
    api, operator = quiet_live
    answers = {}
    chal = challenge(api, operator)
    answers["wrong person"] = verify(api, operator, neutral="mallory-1", turns=[pick(chal).replace("alice", "mallory")], chal=chal)[0]
    chal = challenge(api, operator)
    answers["wrong direction"] = verify(api, operator, turns=[pick(chal, right_yaw="+0.35", left_yaw="-0.35")], chal=chal)[0]
    answers["still photo"] = verify(api, operator, neutral="alice-1", turns=["alice-1"])[0]
    chal = challenge(api, operator)
    answers["face swapped midway"] = verify(api, operator, turns=[pick(chal).replace("alice", "mallory")], chal=chal)[0]
    assert {k: r.json() for k, r in answers.items()} == {"wrong person": {"match": False, "reason": "face"}, "wrong direction": {"match": False, "reason": "turn"},
                                                         "still photo": {"match": False, "reason": "turn"}, "face swapped midway": {"match": False, "reason": "turn"}}
    for r in answers.values():
        assert_no_numbers(r)


def test_explain_is_on_by_default():
    assert settings.face_explain is True


def test_the_page_shows_different_words_for_the_two_reasons():
    import re
    from pathlib import Path
    page = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'r.reason === "face"' in page and "Sai khuôn mặt" in page
    assert 'r.reason === "turn"' in page and "chưa qua bước quay mặt" in page
    assert "Không xác minh được. Hãy nhìn thẳng" in page                          # câu chung vẫn còn cho chế độ nghiêm ngặt
    assert re.search(r'if \(r\.score !== undefined\) return `Không khớp \(độ giống', page)      # số chỉ ở nhánh gỡ lỗi


def test_a_pass_with_the_turn_challenge_also_hides_the_measurements(quiet_live):
    api, operator = quiet_live
    chal = challenge(api, operator)
    res, _ = verify(api, operator, turns=[pick(chal)], chal=chal)
    assert res.json() == {"match": True, "valid_for_seconds": 120}
    assert_no_numbers(res)


def test_a_failed_turn_at_enrollment_does_not_report_the_measurements(faces, monkeypatch):
    monkeypatch.setattr(settings, "face_debug", False)
    monkeypatch.setattr(settings, "face_liveness", True)
    make_user("CUSTOMER", "0900000004")
    cust = headers(faces, "CUSTOMER", "0900000004")
    chal = faces.post("/biometric/face/challenge", headers=cust).json()
    res = faces.post("/biometric/face/me", headers=cust, json={"image_b64": b64("alice-1"), "consent": True, "password": PASSWORD,
                                                                 "nonce": chal["nonce"], "turn_b64": [b64("alice-1")]})           # ảnh tĩnh
    assert res.status_code == 422 and res.json()["detail"]["error"] == "LIVENESS_FAILED"
    assert "liveness" not in res.json()["detail"]
    assert_no_numbers(res)
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 0


# ===================================================================== số đo vẫn nằm ở máy chủ
def test_the_numbers_are_kept_server_side_for_the_operators(quiet_live):
    api, operator = quiet_live
    chal = challenge(api, operator)
    verify(api, operator, turns=[pick(chal)], chal=chal)                                         # đạt
    verify(api, operator, neutral="mallory-1", turns=["mallory-2@0.35"])                         # trượt
    rows = query("SELECT action, detail FROM audit_log WHERE action IN ('face_verify_ok', 'face_verify_fail') ORDER BY id")
    assert [r["action"] for r in rows] == ["face_verify_ok", "face_verify_fail"]
    assert all(r["detail"].startswith("score=") and "delta=" in r["detail"] and "same_person=" in r["detail"] for r in rows)


def test_the_enrollment_turn_failure_is_logged_with_its_numbers(faces, monkeypatch):
    monkeypatch.setattr(settings, "face_debug", False)
    monkeypatch.setattr(settings, "face_liveness", True)
    make_user("CUSTOMER", "0900000004")
    cust = headers(faces, "CUSTOMER", "0900000004")
    chal = faces.post("/biometric/face/challenge", headers=cust).json()
    faces.post("/biometric/face/me", headers=cust, json={"image_b64": b64("alice-1"), "consent": True, "password": PASSWORD,
                                                          "nonce": chal["nonce"], "turn_b64": [b64("alice-1")]})
    detail = query("SELECT detail FROM audit_log WHERE action = 'face_enroll_liveness_fail'")[0]["detail"]
    assert "delta=0.0" in detail and "same_person=True" in detail


# ===================================================================== chế độ gỡ lỗi
def test_face_debug_turns_the_numbers_back_on_for_demos_and_calibration(quiet_live, monkeypatch):
    api, operator = quiet_live
    monkeypatch.setattr(settings, "face_debug", True)
    chal = challenge(api, operator)
    ok = verify(api, operator, turns=[pick(chal)], chal=chal)[0].json()
    assert ok["match"] is True and ok["score"] > settings.face_threshold and ok["liveness"]["passed"] is True
    no = verify(api, operator, neutral="mallory-1", turns=["mallory-2@0.35"])[0].json()
    assert no["match"] is False and no["score"] < settings.face_threshold and "liveness" in no


def test_face_debug_is_off_by_default():
    assert settings.face_debug is False
