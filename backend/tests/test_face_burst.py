"""Đăng ký khuôn mặt bằng trung bình vài khung hình (extra_b64) thay vì một ảnh duy nhất.

Hai rủi ro cần chặn: (1) khung hình xấu làm hỏng cả lần đăng ký; (2) trung bình của HAI NGƯỜI KHÁC NHAU khớp với cả hai,
nên khung hình của người khác phải bị từ chối chứ không được lẳng lặng trộn vào."""
import numpy as np

from app.config import settings
from app.db import query
from app.services import face
from tests.test_api import PASSWORD, api, headers, keypair, make_user  # noqa: F401 (fixture)
from tests.test_ext_face import FakeEngine, b64, enroll, faces, users  # noqa: F401 (fixture)


def stored_vector():
    return face.vector_of(query("SELECT embedding, embedding_enc FROM face_templates")[0])


def unit(text):
    v = np.asarray(FakeEngine().embed(text.encode()))
    return v / np.linalg.norm(v)


def with_extras(api, admin, extras, image="alice-1", phone="0900000002"):
    return api.post("/biometric/face/enroll", headers=admin, json={
        "phone": phone, "image_b64": b64(image), "consent": True, "password": PASSWORD, "extra_b64": [b64(e) for e in extras]})


def test_the_stored_template_is_the_normalised_mean_of_all_frames(faces, users):
    admin, _ = users
    assert with_extras(faces, admin, ["alice-2", "alice-3"]).status_code == 201
    want = unit("alice-1") + unit("alice-2") + unit("alice-3")
    want = want / np.linalg.norm(want)
    got = np.asarray(stored_vector())
    assert np.allclose(got, want, atol=1e-6)
    assert abs(np.linalg.norm(got) - 1) < 1e-6                                   # vẫn là vector đơn vị như một ảnh
    assert not np.allclose(got, unit("alice-1"), atol=1e-3)                      # thật sự khác bản chỉ có ảnh chính


def test_the_averaged_template_is_at_least_as_close_to_every_frame_as_a_single_frame(faces, users):
    admin, _ = users
    with_extras(faces, admin, ["alice-2", "alice-3", "alice-4"])
    mean = stored_vector()
    single = unit("alice-1").tolist()
    frames = ["alice-2", "alice-3", "alice-4", "alice-5"]
    assert min(face.cosine(mean, unit(f).tolist()) for f in frames) >= min(face.cosine(single, unit(f).tolist()) for f in frames)


def test_without_extras_behaviour_is_unchanged(faces, users):
    admin, _ = users
    assert enroll(faces, admin).status_code == 201
    assert np.allclose(stored_vector(), unit("alice-1"), atol=1e-6)
    assert with_extras(faces, admin, []).status_code == 201                      # danh sách rỗng = như không gửi


def test_a_frame_of_another_person_rejects_the_whole_enrollment_and_is_logged(faces, users):
    admin, _ = users
    res = with_extras(faces, admin, ["alice-2", "mallory-1"])
    assert res.status_code == 422 and res.json()["detail"]["error"] == "BURST_MISMATCH"
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 0        # không lưu gì
    assert [r["action"] for r in query("SELECT action FROM audit_log WHERE action LIKE 'face_enroll%%'")] == ["face_enroll_burst_mismatch"]


def test_frames_without_a_face_or_with_many_faces_are_skipped_not_fatal(faces, users):
    admin, _ = users
    assert with_extras(faces, admin, ["noface-1", "alice-2", "many-1"]).status_code == 201
    want = unit("alice-1") + unit("alice-2")
    assert np.allclose(stored_vector(), want / np.linalg.norm(want), atol=1e-6)  # chỉ gộp các khung dùng được
    assert with_extras(faces, admin, ["noface-1"]).status_code == 201            # toàn khung xấu: dùng ảnh chính


def test_too_many_extra_frames_and_bad_base64_are_refused(faces, users):
    admin, _ = users
    too_many = [f"alice-{i}" for i in range(2, 2 + settings.face_burst_max + 1)]
    assert with_extras(faces, admin, too_many).status_code == 422
    res = faces.post("/biometric/face/enroll", headers=admin, json={
        "phone": "0900000002", "image_b64": b64("alice-1"), "consent": True, "password": PASSWORD, "extra_b64": ["***not base64***"]})
    assert res.status_code == 422
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 0


def test_self_enrollment_averages_too_and_blocks_a_stranger_frame(faces, users):
    cust = headers(faces, "CUSTOMER", "0900000004")
    body = {"image_b64": b64("carol-1"), "consent": True, "password": PASSWORD}
    bad = faces.post("/biometric/face/me", headers=cust, json={**body, "extra_b64": [b64("carol-2"), b64("mallory-1")]})
    assert bad.status_code == 422 and bad.json()["detail"]["error"] == "BURST_MISMATCH"
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 0
    ok = faces.post("/biometric/face/me", headers=cust, json={**body, "extra_b64": [b64("carol-2"), b64("carol-3")]})
    assert ok.status_code == 201
    want = unit("carol-1") + unit("carol-2") + unit("carol-3")
    assert np.allclose(stored_vector(), want / np.linalg.norm(want), atol=1e-6)


def test_the_duplicate_face_check_runs_on_the_averaged_template(faces, users):
    admin, operator = users
    assert with_extras(faces, admin, ["alice-2"], phone="0900000001").status_code == 201
    res = with_extras(faces, admin, ["alice-3"], phone="0900000002")             # cùng người đã gắn vào tài khoản khác
    assert res.status_code in (409, 422) and "DUPLICATE" in str(res.json()).upper()


def test_the_page_sends_extra_frames_from_both_enrollment_forms(api):
    html = api.get("/").text
    assert 'await captureLive("#cam-enroll", "#enroll-out", enrollMe, EXTRA_FRAMES)' in html           # tự đăng ký
    assert 'frames("#cam-enroll", EXTRA_FRAMES)' in html and "image_b64: image, extra_b64" in html     # ADMIN đăng ký bằng camera
    assert 'captureLive(videoSel, outSel);' in html and 'verifyWithCamera' in html                      # xác minh vẫn chỉ một ảnh
    assert "BURST_MISMATCH" in html
