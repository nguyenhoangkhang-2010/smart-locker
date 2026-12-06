"""Giao diện: nút bị khóa phải trông khác nút bấm được (lỗi đã gặp: "Xác minh tôi" bị khóa nhưng trông như dùng được)."""
import re

import pytest

from tests.test_api import api, keypair  # noqa: F401 (fixture)


def test_disabled_buttons_look_disabled_and_do_not_react_to_hover(api):
    page = api.get("/").text
    rule = re.search(r"\.btn:disabled\s*\{([^}]*)\}", page)
    assert rule, "thiếu kiểu cho .btn:disabled"
    assert re.search(r"(^|[\s;])opacity\s*:\s*0?\.[0-6]\d*\s*[;}]?", rule.group(1)) and "cursor: not-allowed" in rule.group(1)   # mờ rõ rệt
    assert ".btn:disabled:hover" in page and ".btn.primary:disabled:hover" in page          # rê chuột không làm nút khóa sáng lên
    assert re.search(r'<button class="btn" id="face-verify" disabled>', page)               # khóa cho tới khi bật camera


def test_the_shipper_and_recipient_page_refreshes_itself_instead_of_needing_a_manual_reload(api):
    """Lỗi đã gặp: lấy hàng xong mà trang người nhận vẫn "Đang chờ lấy" cho tới khi bấm Tải lại (trang này không có WebSocket)."""
    page = api.get("/").text
    assert re.search(r"setInterval\(\(\) => \{[^}]*state\.view === \"my\"[^}]*loadMine\(true\)[^}]*\}, 6000\)", page)    # thăm dò mỗi 6 giây
    assert "visibilitychange" in page                                                                                   # quay lại tab thì tải ngay
    assert "stopMyPoll(); document.querySelectorAll" in page                                                            # đăng xuất thì dừng
    assert "keep" in page and '$("#mp-parcel").value = keep' in page                                                    # tải lại không làm mất đơn đang chọn
    assert 'addEventListener("click", () => loadMine())' in page                                                       # nút Tải lại không truyền sự kiện làm "quiet"


def test_the_dashboard_lists_enrolled_faces_and_erases_only_with_the_admins_password(api):
    """ADMIN xem được ai đã đăng ký khuôn mặt và xóa được; xóa phải xác nhận và nhập lại mật khẩu; tính năng tắt thì ẩn thẻ."""
    page = api.get("/").text
    assert re.search(r'id="facelist-card"[^>]* hidden>', page) and 'id="facelist"' in page and 'id="facelist-reload"' in page
    assert 'api("/biometric/face")' in page                                                        # danh sách
    block = page[page.index("async function removeFace"):page.index('$("#facelist-reload")')]
    assert "confirm(" in block and "askPassword(" in block                                         # hỏi lại, rồi xin mật khẩu
    assert 'method: "DELETE"' in block and "password: pw" in block                                 # gửi kèm mật khẩu
    assert "if (e.status === 404) { faceList.off = true;" in page                                  # 404 = tính năng tắt: ẩn thẻ, thôi hỏi
    assert "loadPending(); loadFaceList();" in page                                                # tải cùng lúc với danh sách chờ duyệt
    assert 'faceList.off = false' in page                                                          # đăng nhập lại thì thử lại


def test_the_face_messages_never_print_a_number_the_server_did_not_send(api):
    """Mặc định FACE_DEBUG tắt: máy chủ không gửi số đo, giao diện không được in số hay ngưỡng (chỉ lý do thô: sai khuôn mặt hay chưa quay đạt)."""
    page = api.get("/").text
    uses = [m.start() for m in re.finditer(r"độ giống \$\{r\.score\}", page)]
    assert uses, "không còn đoạn hiện số (chế độ FACE_DEBUG)"
    for i in uses:
        assert "r.score !== undefined" in page[max(0, i - 120): i], "số độ giống được in mà không kiểm tra máy chủ có gửi"
    assert re.search(r"function failText\(r\) \{\s*if \(r\.score !== undefined\) return", page)                # số chỉ ở nhánh gỡ lỗi; không có số thì dùng lý do thô hoặc câu chung
    assert page.count("failText(r)") >= 2 and page.count("scoreText(r)") >= 2                              # cả thẻ nhân viên lẫn thẻ người nhận
    assert "Không khớp (độ giống ${r.score}" not in page.replace("`Không khớp (độ giống ${r.score}, cần từ 0,363)${liveText(r)}`", "")   # chỉ còn trong nhánh gỡ lỗi


# ===================================================================== mã JavaScript của dashboard phải chạy được
def _inline_scripts(page):
    return [m.group(1) for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", page, re.S)]


@pytest.fixture
def node():
    import shutil
    path = shutil.which("node")
    if not path:
        pytest.skip("máy này chưa cài Node.js (dùng để kiểm cú pháp JavaScript)")
    return path


def test_the_dashboard_script_has_no_syntax_error_or_duplicate_declaration(api, node, tmp_path):
    """Lỗi đã gặp: khai báo trùng tên (SVGNS) làm cả trang trắng bóc, mà test chỉ đọc chữ trong trang thì không thấy.
    `node --check` bắt lỗi cú pháp và khai báo trùng ngay khi phân tích."""
    import subprocess
    scripts = _inline_scripts(api.get("/").text)
    assert scripts, "không tìm thấy mã JavaScript trong trang"
    for i, code in enumerate(scripts):
        f = tmp_path / f"dashboard_{i}.js"
        f.write_text(code, encoding="utf-8")
        run = subprocess.run([node, "--check", str(f)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert run.returncode == 0, run.stderr[:600]


def test_the_syntax_check_really_catches_a_duplicate_declaration(node, tmp_path):
    import subprocess
    f = tmp_path / "dup.js"
    f.write_text('const SVGNS = "a";\nconst SVGNS = "b";\n', encoding="utf-8")
    assert subprocess.run([node, "--check", str(f)], capture_output=True).returncode != 0


def test_the_face_scan_ring_is_built_for_every_camera(api):
    page = api.get("/").text
    assert 'forEach(faceid)' in page and '["#cam", "#my-cam", "#cam-enroll"]' in page          # cả ba camera đều có khung tròn
    assert "FID_SEGMENTS = 8" in page and "function ringArc(i)" in page                          # 8 cung đèn như 8 ngăn
    for state in ('"look"', '"turn"', '"busy"'):
        assert f"fid.set({state}" in page, state                                                 # các bước của thử thách quay mặt có phản hồi
    assert page.count('fid.set("busy")') == 2                                                      # cả đường có thử thách quay mặt lẫn đường chụp một ảnh đều báo "đang kiểm tra"
    assert page.count(".result(") >= 6                                                           # kết quả (xanh/đỏ) ở xác minh và đăng ký
    assert "@media (prefers-reduced-motion: reduce)" in page and ".fid[data-state=\"busy\"] .seg { animation: none" in page
    assert "faceids.forEach((f) => f.show(false))" in page                                       # tắt camera thì ẩn khung
