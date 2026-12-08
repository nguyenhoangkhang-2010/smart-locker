"""Camera không được sáng mãi sau khi quét mặt: có nút Tắt, tự tắt khi xong việc, khi rảnh, khi rời tab hoặc đóng cửa sổ.
Kiểm cấu trúc trang; hành vi thật (đèn tắt, luồng kết thúc) kiểm bằng trình duyệt."""
import re

from tests.test_api import api, headers, keypair  # noqa: F401 (fixture)


def page(api):
    return api.get("/").text


def body_of(html, name):
    """Thân của hàm JS một dòng hoặc nhiều dòng, tính từ 'function name(' tới hàm kế tiếp ở cột 0."""
    start = html.index(f"function {name}(")
    m = re.search(r"\n(?:function |const |let |\[|\$\(|document\.)", html[start + 1:])
    return html[start: start + 1 + (m.start() if m else 4000)]


def test_every_camera_has_a_visible_stop_button_that_starts_hidden(api):
    html = page(api)
    for stop in ("cam-stop", "my-cam-stop", "cam-enroll-stop"):
        assert re.search(rf'<button[^>]*id="{stop}"[^>]*hidden[^>]*>Tắt camera</button>', html), stop
        assert f'$("#{stop}").addEventListener("click", () => stopCam(' in html, stop


def test_stopping_really_ends_the_camera_stream_not_just_hides_the_picture(api):
    stop = body_of(page(api), "stopCam")
    assert "getTracks().forEach((t) => t.stop())" in stop and "camStream = null" in stop     # đèn camera tắt khi mọi track dừng
    assert "srcObject = null" in stop and "clearTimeout(camIdle)" in stop


def test_the_buttons_follow_the_camera_state(api):
    html = page(api)
    ui = body_of(html, "camUi")
    assert "$(start).hidden = on" in ui and "$(stop).hidden = !on" in ui
    assert '$("#face-verify").disabled = $("#my-face-verify").disabled = !on' in ui          # chưa bật camera thì chưa cho xác minh
    assert "camUi(); touchCam();" in body_of(html, "startCamera")                            # bật xong thì đổi nút và bắt đầu đếm rảnh


def test_camera_turns_itself_off_after_a_successful_verify_or_enrolment(api):
    html = page(api)
    assert html.count("setTimeout(() => stopCam(), CAM_DONE_MS)") == 3                       # xác minh (nhân viên), xác minh (người nhận), đăng ký cho nhân viên
    assert '$("#enroll-dialog").addEventListener("close", () => stopCam())' in html          # đăng ký của chính mình: đóng cửa sổ là tắt


def test_camera_turns_itself_off_when_idle_or_when_the_user_leaves(api):
    html = page(api)
    assert re.search(r"const CAM_IDLE_MS = 60000", html)
    assert '["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, touchCam, true))' in html     # còn thao tác thì còn bật
    assert re.search(r'visibilitychange", \(\) => \{ if \(document\.hidden\) stopCam\(', html)
    assert 'if (name !== "face") stopCam(' in body_of(html, "showPane")
    assert "stopCam();" in body_of(html, "showLogin")                                       # đăng xuất vẫn tắt


def test_a_failed_verify_keeps_the_camera_for_a_retry(api):
    html = page(api)
    fail = html[html.index('else faceMsg(`${failText(r)}. Đã ghi cảnh báo`, "bad");'):][:200]
    assert "stopCam" not in fail.split("\n")[0]
