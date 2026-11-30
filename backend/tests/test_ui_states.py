"""Giao diện: nút bị khóa phải trông khác nút bấm được (lỗi đã gặp: "Xác minh tôi" bị khóa nhưng trông như dùng được)."""
import re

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
