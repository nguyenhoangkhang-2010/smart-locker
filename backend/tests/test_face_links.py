"""Một người có hai tài khoản (ví dụ quản trị viên cũng nhận hàng): mặc định một khuôn mặt chỉ gắn một tài khoản; ADMIN khai báo rõ
từng cặp thì cặp đó mới dùng chung khuôn mặt, và cặp đó không được tạo đơn giá trị cao cho nhau (không tự gửi hàng cho mình rồi tự lấy)."""
import pytest

from app.config import settings
from app.db import query
from tests.test_account_security import actions, error
from tests.test_api import PASSWORD, api, headers, keypair, make_user  # noqa: F401 (fixture)
from tests.test_ext_face import b64, faces  # noqa: F401 (fixture)

LINKS = "/biometric/face/links"
LOCKER = "LOCKER-HCM-001"


@pytest.fixture
def people(faces):
    return {"admin": headers(faces, "ADMIN", "0900000001"), "op": headers(faces, "OPERATOR", "0900000002"),
            "ship": headers(faces, "SHIPPER", "0900000003"), "cust": headers(faces, "CUSTOMER", "0900000004"),
            "cust2": headers(faces, "CUSTOMER", "0900000005")}


def admin_enroll(api, admin, phone, image):
    return api.post("/biometric/face/enroll", headers=admin, json={"phone": phone, "image_b64": b64(image), "consent": True, "password": PASSWORD})


def self_enroll(api, who, image):
    return api.post("/biometric/face/me", headers=who, json={"image_b64": b64(image), "consent": True, "password": PASSWORD})


def link(api, admin, a="0900000001", b="0900000004", password=PASSWORD):
    return api.post(LINKS, headers=admin, json={"phone_a": a, "phone_b": b, "password": password})


def high_value(api, who, phone="0900000004", pid="5001"):
    return api.post("/parcels", headers=who, json={"parcel_id": pid, "recipient_phone": phone, "locker_id": LOCKER, "require_face": True})


# ===================================================================== khai báo cặp

def test_a_declared_pair_may_share_a_face_and_each_use_is_logged(faces, people):
    assert admin_enroll(faces, people["admin"], "0900000001", "alice-1").status_code == 201
    assert error(self_enroll(faces, people["cust"], "alice-2")) == "FACE_DUPLICATE"                  # chưa khai báo thì bị chặn
    assert link(faces, people["admin"]).status_code == 201
    assert self_enroll(faces, people["cust"], "alice-2").status_code == 201                          # khai báo rồi thì được
    assert actions("face_link_add") == ["face_link_add"] and actions("face_duplicate_linked") == ["face_duplicate_linked"]
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 2


def test_a_link_covers_only_its_own_pair(faces, people):
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    link(faces, people["admin"])
    assert error(self_enroll(faces, people["cust2"], "alice-3")) == "FACE_DUPLICATE"                 # tài khoản khác vẫn không được lấy khuôn mặt này
    assert self_enroll(faces, people["cust"], "alice-2").status_code == 201


def test_declaring_a_link_needs_the_admin_password_and_two_real_different_accounts(faces, people):
    assert link(faces, people["admin"], password="sai-mat-khau-1").status_code in (401, 403)
    assert link(faces, people["admin"], b="0999999999").status_code == 404
    assert link(faces, people["admin"], b="0900000001").status_code == 422
    assert query("SELECT count(*) AS n FROM face_links")[0]["n"] == 0
    assert link(faces, people["admin"]).status_code == 201
    assert link(faces, people["admin"], a="0900000004", b="0900000001").status_code == 201          # thứ tự đảo vẫn là cùng một cặp
    assert query("SELECT count(*) AS n FROM face_links")[0]["n"] == 1


def test_only_an_admin_can_read_or_change_links(faces, people):
    for who in ("op", "ship", "cust"):
        assert faces.get(LINKS, headers=people[who]).status_code == 403
        assert link(faces, people[who]).status_code == 403
        assert faces.request("DELETE", LINKS, headers=people[who], json={"phone_a": "0900000001", "phone_b": "0900000004", "password": PASSWORD}).status_code == 403
    assert faces.get(LINKS).status_code == 401
    assert query("SELECT count(*) AS n FROM face_links")[0]["n"] == 0


def test_removing_a_link_blocks_new_sharing_and_is_logged(faces, people):
    link(faces, people["admin"])
    res = faces.request("DELETE", LINKS, headers=people["admin"], json={"phone_a": "0900000004", "phone_b": "0900000001", "password": PASSWORD})
    assert res.status_code == 200
    assert faces.request("DELETE", LINKS, headers=people["admin"], json={"phone_a": "0900000004", "phone_b": "0900000001", "password": PASSWORD}).status_code == 404
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    assert error(self_enroll(faces, people["cust"], "alice-2")) == "FACE_DUPLICATE"
    assert actions("face_link_remove") == ["face_link_remove"]


# ===================================================================== danh sách

def test_the_list_shows_declared_pairs_and_pairs_that_already_share_a_face(faces, people):
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    self_enroll(faces, people["cust"], "carol-1")
    self_enroll(faces, people["cust2"], "dave-1")
    query("UPDATE face_templates SET embedding_enc = (SELECT embedding_enc FROM face_templates f2 JOIN users u ON u.user_id = f2.user_id WHERE u.phone = '0900000001') "
          "WHERE user_id = (SELECT user_id FROM users WHERE phone = '0900000004')")                  # dựng sẵn cặp trùng như dữ liệu cũ
    body = faces.get(LINKS, headers=people["admin"]).json()
    assert body["links"] == []
    assert [(d["phone_a"], d["phone_b"]) for d in body["duplicates"]] == [("0900000001", "0900000004")]
    assert "score" not in str(body) and "embedding" not in str(body)
    link(faces, people["admin"])
    body = faces.get(LINKS, headers=people["admin"]).json()
    assert body["duplicates"] == [] and [(x["phone_a"], x["phone_b"]) for x in body["links"]] == [("0900000001", "0900000004")]


# ===================================================================== không tự gửi hàng giá trị cao cho mình

def test_a_declared_pair_cannot_send_each_other_high_value_parcels(faces, people):
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    link(faces, people["admin"])
    self_enroll(faces, people["cust"], "alice-2")
    res = high_value(faces, people["admin"])
    assert res.status_code == 422 and res.json()["detail"]["error"] == "SELF_DEAL"
    assert query("SELECT count(*) AS n FROM parcels")[0]["n"] == 0
    assert faces.post("/parcels", headers=people["admin"], json={"parcel_id": "5002", "recipient_phone": "0900000004", "locker_id": LOCKER}).status_code == 201   # đơn thường thì không sao


def test_the_same_face_is_enough_to_block_even_without_a_declaration(faces, people):
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    self_enroll(faces, people["cust"], "carol-1")
    query("UPDATE face_templates SET embedding_enc = (SELECT embedding_enc FROM face_templates f2 JOIN users u ON u.user_id = f2.user_id WHERE u.phone = '0900000001') "
          "WHERE user_id = (SELECT user_id FROM users WHERE phone = '0900000004')")
    assert high_value(faces, people["admin"]).json()["detail"]["error"] == "SELF_DEAL"


def test_another_person_can_still_send_the_high_value_parcel(faces, people):
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    link(faces, people["admin"])
    self_enroll(faces, people["cust"], "alice-2")
    make_user("OPERATOR", "0900000009")
    admin_enroll(faces, people["admin"], "0900000009", "erin-1")
    erin = headers(faces, "OPERATOR", "0900000009")
    assert high_value(faces, people["ship"]).status_code == 201                                      # shipper không cùng người với người nhận
    assert query("SELECT count(*) AS n FROM parcels")[0]["n"] == 1
    assert erin


def test_the_page_lets_the_admin_declare_pairs_and_explains_the_duplicate_error(api):
    html = api.get("/").text
    assert 'id="links-card"' in html and "/biometric/face/links" in html
    assert "SELF_DEAL" in html


def test_removing_a_link_also_needs_the_admin_password(faces, people):
    link(faces, people["admin"])
    wrong = faces.request("DELETE", LINKS, headers=people["admin"], json={"phone_a": "0900000001", "phone_b": "0900000004", "password": "sai-mat-khau-1"})
    assert wrong.status_code in (401, 403)
    assert query("SELECT count(*) AS n FROM face_links")[0]["n"] == 1


def test_a_declaration_alone_blocks_self_dealing_even_when_the_faces_differ(faces, people):
    self_enroll(faces, people["cust"], "carol-1")                      # người nhận có khuôn mặt, ADMIN chưa đăng ký khuôn mặt nào
    assert link(faces, people["admin"]).status_code == 201
    res = high_value(faces, people["admin"])
    assert res.status_code == 422 and res.json()["detail"]["error"] == "SELF_DEAL"                 # đã khai báo là cùng một người thì thôi


# ===================================================================== chỉ nhân viên với người nhận mới khai báo được

def test_only_one_staff_and_one_customer_account_can_be_declared_as_one_person(faces, people):
    for a, b in (("0900000001", "0900000002"),            # ADMIN và OPERATOR
                 ("0900000002", "0900000001"),
                 ("0900000004", "0900000005"),            # hai người nhận
                 ("0900000003", "0900000004"),            # shipper và người nhận
                 ("0900000001", "0900000003")):           # ADMIN và shipper
        res = link(faces, people["admin"], a=a, b=b)
        assert res.status_code == 422 and res.json()["detail"]["error"] == "LINK_NOT_ALLOWED", (a, b)
    assert query("SELECT count(*) AS n FROM face_links")[0]["n"] == 0
    assert link(faces, people["admin"], a="0900000001", b="0900000004").status_code == 201          # ADMIN và người nhận
    assert link(faces, people["admin"], a="0900000002", b="0900000005").status_code == 201          # OPERATOR và người nhận


def test_two_staff_accounts_never_share_a_face_even_if_a_link_row_exists(faces, people):
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    ids = {r["phone"]: str(r["user_id"]) for r in query("SELECT phone, user_id FROM users")}
    from app.services import face as face_svc
    x, y = face_svc.link_pair(ids["0900000001"], ids["0900000002"])
    query("INSERT INTO face_links (user_a, user_b) VALUES (%s, %s)", (x, y))                          # dòng khai báo bị chèn thẳng vào DB
    dup = admin_enroll(faces, people["admin"], "0900000002", "alice-2")
    assert dup.status_code == 409 and error(dup) == "FACE_DUPLICATE"
    assert query("SELECT count(*) AS n FROM face_templates")[0]["n"] == 1


def test_the_list_says_which_duplicate_pairs_can_be_declared(faces, people):
    admin_enroll(faces, people["admin"], "0900000001", "alice-1")
    admin_enroll(faces, people["admin"], "0900000002", "bob-1")
    self_enroll(faces, people["cust"], "carol-1")
    same = "(SELECT embedding_enc FROM face_templates f2 JOIN users u ON u.user_id = f2.user_id WHERE u.phone = '0900000001')"
    for phone in ("0900000002", "0900000004"):
        query(f"UPDATE face_templates SET embedding_enc = {same} WHERE user_id = (SELECT user_id FROM users WHERE phone = %s)", (phone,))
    dups = {(d["phone_a"], d["phone_b"]): d["linkable"] for d in faces.get(LINKS, headers=people["admin"]).json()["duplicates"]}
    assert dups == {("0900000001", "0900000002"): False,           # hai nhân viên: chỉ còn cách xóa một khuôn mặt
                    ("0900000001", "0900000004"): True,            # nhân viên và người nhận: khai báo được
                    ("0900000002", "0900000004"): True}


def test_the_page_hides_the_declare_button_for_pairs_that_cannot_be_declared(api):
    html = api.get("/").text
    assert "x.linkable ?" in html and "LINK_NOT_ALLOWED" in html
