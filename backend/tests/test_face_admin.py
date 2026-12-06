"""ADMIN xem danh sách khuôn mặt đã đăng ký và xóa của người khác: phân quyền, bắt nhập lại mật khẩu, không lộ vector, có nhật ký,
và hệ quả (xóa mặt thì người đó không còn bị đòi xác minh khi mở khẩn cấp)."""
import pytest

from app.config import settings
from app.db import query
from tests.test_api import PASSWORD, api, headers, keypair, make_user  # noqa: F401 (fixture)
from tests.test_ext_face import LOCKER, b64, enroll, faces, users  # noqa: F401 (fixture)


def erase(faces, who, phone="0900000002", **body):
    return faces.request("DELETE", f"/biometric/face/{phone}", json=body or {"password": PASSWORD}, headers=who)


def audit(action):
    return [r["detail"] for r in query("SELECT detail FROM audit_log WHERE action = %s ORDER BY id", (action,))]


# ===================================================================== danh sách
def test_the_admin_sees_who_is_enrolled_but_never_the_vectors(faces, users):
    admin, operator = users
    enroll(faces, admin)
    res = faces.get("/biometric/face", headers=admin)
    assert res.status_code == 200 and len(res.json()) == 1
    row = res.json()[0]
    assert set(row) == {"phone", "role", "consent_at"} and (row["phone"], row["role"]) == ("0900000002", "OPERATOR")
    assert "embedding" not in res.text and "embedding_enc" not in res.text


def test_only_the_admin_may_list_or_erase(faces, users):
    admin, operator = users
    enroll(faces, admin)
    assert faces.get("/biometric/face", headers=operator).status_code == 403
    assert erase(faces, operator).status_code == 403
    for role, phone in (("SHIPPER", "0900000003"), ("CUSTOMER", "0900000004")):
        who = headers(faces, role, phone)
        assert faces.get("/biometric/face", headers=who).status_code == 403
        assert erase(faces, who).status_code == 403
    assert faces.get("/biometric/face").status_code == 401
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 1


# ===================================================================== xóa phải nhập lại mật khẩu
def test_erasing_someone_elses_face_needs_the_admins_password(faces, users):
    admin, operator = users
    enroll(faces, admin)
    assert faces.request("DELETE", "/biometric/face/0900000002", headers=admin).status_code == 422          # không gửi mật khẩu
    assert erase(faces, admin, password="sai").status_code == 403                                           # sai mật khẩu
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 1                                   # chưa mất gì
    assert audit("face_remove") == []

    assert erase(faces, admin).status_code == 200
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 0
    assert audit("face_remove") == ["0900000002"]                                                           # nhật ký ghi đúng người bị xóa


def test_erasing_one_person_leaves_everyone_else_enrolled(faces, users):
    admin, operator = users
    make_user("OPERATOR", "0900000005")
    enroll(faces, admin)
    enroll(faces, admin, phone="0900000005", image="bob-1")
    assert erase(faces, admin).status_code == 200
    left = [r["phone"] for r in faces.get("/biometric/face", headers=admin).json()]
    assert left == ["0900000005"]


def test_erasing_a_person_who_is_not_enrolled_is_a_404(faces, users):
    admin, operator = users
    assert erase(faces, admin).status_code == 404
    assert erase(faces, admin, phone="0999999999").status_code == 404
    assert audit("face_remove") == []


def test_the_feature_being_off_hides_the_admin_endpoints(api):
    assert settings.face_enabled is False
    admin = headers(api, "ADMIN", "0900000001")
    assert api.get("/biometric/face", headers=admin).status_code == 404
    assert api.request("DELETE", "/biometric/face/0900000002", json={"password": PASSWORD}, headers=admin).status_code == 404


# ===================================================================== hệ quả của việc xóa
def test_after_the_admin_erases_a_face_that_person_is_no_longer_asked_to_verify(faces, users):
    """Đúng như thiết kế: chưa đăng ký thì mở khẩn cấp không bị đòi xác minh. Vì vậy xóa mặt phải có mật khẩu và nhật ký."""
    admin, operator = users
    enroll(faces, admin)
    url = f"/lockers/{LOCKER}/compartments/3/open"
    refused = faces.post(url, headers=operator)
    assert refused.status_code == 403 and refused.json()["detail"]["error"] == "FACE_REQUIRED"
    assert erase(faces, admin).status_code == 200
    assert faces.post(url, headers=operator).status_code == 200


def test_the_person_can_enroll_again_after_the_admin_erased_the_face(faces, users):
    admin, operator = users
    enroll(faces, admin)
    assert erase(faces, admin).status_code == 200
    assert enroll(faces, admin, image="alice-2").status_code == 201
    assert len(faces.get("/biometric/face", headers=admin).json()) == 1
