"""Giao diện "bức tường tủ": cấu trúc phải giữ đúng sau khi thiết kế lại. Viết lại khung HTML dễ làm mất một phần tử mà JavaScript cần,
và các test cũ chỉ đọc chữ nên không thấy; ở đây kiểm cả ràng buộc của thiết kế (tab, cột tủ, bức tường, chữ thường, màn hình nhỏ)."""
import re
from html.parser import HTMLParser

import pytest

from tests.test_api import api, keypair  # noqa: F401 (fixture)


@pytest.fixture
def page(api):
    return api.get("/").text


def split(page):
    cut = page.index("<script>", page.index("</style>"))
    return page[:cut], page[cut:]


class Collect(HTMLParser):
    """Gom phần tử có thuộc tính cần xem: tag, thuộc tính, và chuỗi tổ tiên (để biết nằm trong khối nào)."""

    def __init__(self):
        super().__init__()
        self.stack, self.items = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.items.append((tag, a, [(t, d) for t, d in self.stack]))
        if tag not in ("input", "br", "img", "meta", "link", "path", "circle", "rect", "polygon"):
            self.stack.append((tag, a))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def parse(page):
    html, _ = split(page)
    c = Collect()
    c.feed(html)
    return c.items


def inside(item, tag, cls=None, ident=None):
    return any(t == tag and (cls is None or cls in (d.get("class") or "").split()) and (ident is None or d.get("id") == ident) for t, d in item[2])


# ===================================================================== không mất phần tử nào mà mã cần
def test_every_element_the_script_looks_up_exists_in_the_markup(page):
    html, js = split(page)
    used = set(re.findall(r'\$\("#([\w-]+)"\)', js)) | set(re.findall(r'getElementById\("([\w-]+)"\)', js))
    have = set(re.findall(r'\sid="([\w-]+)"', html))
    created_by_script = {"map-legend"}                                       # chú giải bản đồ do renderMap tạo
    assert sorted(used - have - created_by_script) == []
    assert len(used) > 100                                                   # kiểm tra có thật sự quét được


# ===================================================================== tab
def test_each_tab_has_one_pane_and_the_wall_is_open_first(page):
    items = parse(page)
    tabs = {a["data-pane"]: a for t, a, anc in items if t == "button" and inside((t, a, anc), "nav") and "data-pane" in a}
    panes = {a["data-pane"]: a for t, a, anc in items if t == "section" and "data-pane" in a}
    assert set(tabs) == set(panes) == {"wall", "charts", "events", "face", "admin"}
    open_now = [name for name, a in panes.items() if "on" in a["class"].split()]
    assert open_now == ["wall"]
    assert "hidden" in tabs["admin"] and "hidden" in panes["admin"]          # chỉ ADMIN thấy Quản trị; JS bật khi đúng quyền


def test_the_tabs_follow_the_aria_tab_pattern(page):
    items = parse(page)
    ids = {a["id"] for t, a, anc in items if "id" in a}
    nav = [a for t, a, anc in items if t == "nav" and a.get("id") == "nav"][0]
    assert nav["role"] == "tablist"
    tabs = [a for t, a, anc in items if t == "button" and "data-pane" in a and inside((t, a, anc), "nav")]
    assert [a["aria-selected"] for a in tabs] == ["true", "false", "false", "false", "false"]
    assert [a.get("tabindex") for a in tabs] == [None, "-1", "-1", "-1", "-1"]          # chỉ tab đang chọn nằm trong thứ tự Tab
    for a in tabs:
        assert a["role"] == "tab" and a["aria-controls"] in ids
    panes = [a for t, a, anc in items if t == "section" and "data-pane" in a]
    controlled = sorted(a["aria-controls"] for a in tabs)
    assert controlled == sorted(p["id"] for p in panes)                                        # mỗi tab trỏ đúng một khung có thật, không khung nào bị bỏ sót
    for p in panes:
        assert p["role"] == "tabpanel" and p["aria-labelledby"] in ids
        owner = [a for a in tabs if a["aria-controls"] == p["id"]][0]
        assert owner["id"] == p["aria-labelledby"] and owner["data-pane"] == p["data-pane"]     # khung và tab gọi nhau đúng chiều


def test_arrow_keys_home_and_end_move_between_tabs(page):
    _, js = split(page)
    for key in ('"ArrowLeft"', '"ArrowRight"', '"Home"', '"End"'):
        assert key in js
    assert "showPane(tabs[to].dataset.pane); tabs[to].focus();" in js


# ===================================================================== bố cục: danh sách tủ bên trái, bức tường là tâm điểm
def test_the_locker_list_and_map_live_in_the_rail_and_the_wall_is_the_first_card(page):
    items = parse(page)
    by_id = {a["id"]: (t, a, anc) for t, a, anc in items if "id" in a}
    for ident in ("lockers", "map", "btn-add-locker"):
        assert inside(by_id[ident], "aside", "rail"), ident
    assert inside(by_id["comps"], "div", "wall") and inside(by_id["comps"], "section", ident="pane-wall")
    first_card = [a for t, a, anc in items if t == "div" and "card" in (a.get("class") or "").split() and inside((t, a, anc), "section", ident="pane-wall")][0]
    assert "wall" in first_card["class"].split()                                           # bức tường đứng đầu, trước chi tiết và cảnh báo
    for ident in ("k-online", "k-fill", "k-wait", "k-alerts"):
        assert inside(by_id[ident], "section", "strip"), ident


def test_the_old_card_kit_is_gone(page):
    html, _ = split(page)
    assert 'class="tile' not in html and 'class="kpis"' not in html and 'class="row2"' not in html
    assert ".card h2::before" not in page                                                     # ô vuông vàng trước mỗi tiêu đề


def test_every_locker_in_the_list_shows_a_fill_meter(page):
    _, js = split(page)
    assert 'class: "fillbar"' in js and 'role: "img"' in js and "ngăn có hàng` }, h(\"i\"" in js


# ===================================================================== chữ thường, không giãn chữ
def test_labels_are_sentence_case_except_the_one_sign_on_the_login_art(page):
    css = page[page.index("<style>"): page.index("</style>")]
    uppercase = [m.start() for m in re.finditer(r"text-transform:\s*uppercase", css)]
    assert len(uppercase) == 1
    rule = css[css.rfind("{", 0, uppercase[0]) - 40: uppercase[0]]
    assert ".art-copy h2" in rule                                                             # biển hiệu: chữ hoa là chủ ý duy nhất


def test_the_palette_is_steel_not_cream(page):
    css = page[page.index("<style>"): page.index("</style>")]
    assert "--page: #e9ebee" in css and "--page: #12161b" in css
    assert "#efede6" not in css and "#111315" not in css                                      # nền be và đen pha màu của kiểu mặc định


# ===================================================================== màn hình nhỏ
def test_small_screens_have_their_own_layouts(page):
    css = page[page.index("<style>"): page.index("</style>")]
    for width in (1100, 900, 720):
        assert f"@media (max-width: {width}px)" in css, width
    assert ".rail { display: contents; }" in css                                               # danh sách tủ thành dải cuộn ngang, bản đồ xuống dưới
    assert "grid-auto-flow: column" in css and ".comps { grid-template-columns: repeat(2, minmax(0, 1fr))" in css
    assert ".who .status, .who #who, .who #my-who { display: none; }" in css                  # thanh trên gọn lại thành một hàng


def test_the_orders_table_becomes_labelled_cards_on_small_screens(page):
    html, js = split(page)
    css = page[page.index("<style>"): page.index("</style>")]
    assert "ordersTable([" in js and "stack: true" in js and '"data-label": head[i]' in js
    assert "table.stack td::before { content: attr(data-label)" in css and "table.stack td:empty { display: none; }" in css
    assert "table.stack thead { position: absolute; left: -9999px; }" in css                  # tiêu đề cột ẩn khỏi mắt nhưng vẫn cho trình đọc màn hình


def test_the_emergency_open_buttons_are_quiet_until_hovered(page):
    css = page[page.index("<style>"): page.index("</style>")]
    rest = re.search(r"\.comp \.btn \{([^}]*)\}", css).group(1)
    assert "background: transparent" in rest and "color: var(--critical)" not in rest         # tám nút đỏ giống nhau trên một bức tường là quá ồn
    assert ".comp .btn:hover { background: var(--crit-bg)" in css


def test_inputs_are_at_least_16px_on_phones_so_the_browser_does_not_zoom_in(page):
    """Lỗi đã gặp trên khổ điện thoại: ô nhập 15px làm trình duyệt tự phóng to và đẩy hộp thoại lệch khỏi màn hình khi bấm vào."""
    css = page[page.index("<style>"): page.index("</style>")]
    block = css[css.index("@media (max-width: 720px)"):]
    assert re.search(r"input, select, dialog input, \.login-panel input, \.login-panel select \{ font-size: 16px; \}", block)


def test_dialog_and_form_inputs_shrink_to_their_container(page):
    """Lỗi đã gặp ở khổ hẹp: ô nhập giữ bề rộng riêng nên tràn ra ngoài hộp thoại và bị cắt bên phải."""
    css = page[page.index("<style>"): page.index("</style>")]
    assert "dialog input, dialog select, .form input, .form select, .form textarea { width: 100%; min-width: 0; }" in css
    assert "dialog form, dialog .stack { display: grid; grid-template-columns: minmax(0, 1fr);" in css
    assert ".form { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);" in css and "dialog .pair { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);" in css


def test_date_columns_of_the_orders_table_do_not_break_between_day_and_time(page):
    _, js = split(page)
    assert "time: [4, 5, 6, 7] });" in js and '(opt.time || []).includes(i) ? "time" : ""' in js
    css = page[page.index("<style>"): page.index("</style>")]
    assert "td.time { white-space: nowrap;" in css


# ===================================================================== kiểu phẳng: ít thẻ bo góc, màu chỉ ở chỗ cần
def test_corners_are_small_and_no_panel_is_a_rounded_card(page):
    css = page[page.index("<style>"): page.index("</style>")]
    assert "--r-panel: 0; --r-ctl: 2px; --r-chip: 2px;" in css
    radii = [int(m) for m in re.findall(r"border-radius:\s*(\d+)px", css)]
    assert max(radii) <= 4, sorted(set(radii))                               # không còn góc 10, 12, 14 px của kiểu thẻ tròn


def test_no_coloured_left_stripes_and_no_tinted_alert_cards(page):
    css = page[page.index("<style>"): page.index("</style>")]
    assert not re.search(r"border-left:\s*\d+px solid var\(--(sev|brand|critical)", css)
    assert "box-shadow: inset 4px 0 0 var(--brand)" not in css                  # vạch vàng bên trái hàng tủ đang chọn
    assert "color-mix(in srgb, var(--sev" not in css                            # nền hồng của cảnh báo


def test_locker_rows_are_ruled_rows_and_the_selected_one_inverts(page):
    css = page[page.index("<style>"): page.index("</style>")]
    assert '.locker[aria-pressed="true"] { background: var(--steel); color: var(--on-steel);' in css
    assert ".state .n { background: var(--critical)" in css                     # số cảnh báo là chỗ tô đỏ duy nhất của hàng
    _, js = split(page)
    assert 'class: "n", title: `${l.open_alerts} cảnh báo đang mở`' in js


def test_the_four_figures_sit_on_one_even_grid(page):
    """Lỗi đã gặp: dải số xếp theo flex, mỗi cột cao thấp khác nhau nên số và nhãn lệch nhau."""
    css = page[page.index("<style>"): page.index("</style>")]
    assert ".strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); align-items: start;" in css
    assert not re.search(r"\.strip\s*\{[^}]*(flex-end|baseline)", css)             # mọi quy tắc .strip: các cột bắt đầu từ cùng mép trên
    assert ".fig { display: grid; grid-template-columns: auto minmax(0, 1fr);" in css


def test_the_admin_tab_is_split_into_three_short_groups(page):
    items = parse(page)
    ids = {a["id"]: (t, a, anc) for t, a, anc in items if "id" in a}
    subs = [a for t, a, anc in items if t == "button" and "data-sub" in a]
    assert [a["data-sub"] for a in subs] == ["orders", "people", "faces"] and [a["aria-selected"] for a in subs] == ["true", "false", "false"]
    assert "hidden" in subs[2]                                                  # nhóm khuôn mặt chỉ hiện khi tính năng bật
    groups = {i: ids[i][1]["data-group"] for i in ("parcel-card", "sms-card", "users-card", "pending-card", "facelist-card")}
    assert groups == {"parcel-card": "orders", "sms-card": "orders", "users-card": "people", "pending-card": "people", "facelist-card": "faces"}
    css = page[page.index("<style>"): page.index("</style>")]
    assert "#admin-row [data-group] { display: none; }" in css and '#admin-row[data-sub="orders"] [data-group="orders"]' in css
    _, js = split(page)
    assert "function syncAdminSub()" in js and js.count("syncAdminSub()") >= 4   # gọi khi vào trang, khi nạp danh sách mặt, khi tính năng tắt


def test_checkboxes_in_forms_are_not_stretched_to_full_width(page):
    """Lỗi đã gặp: quy tắc width:100% cho mọi ô nhập kéo cả ô tích ra hết hàng nên nó nằm trên dòng chữ."""
    css = page[page.index("<style>"): page.index("</style>")]
    assert '.form input[type="checkbox"], dialog input[type="checkbox"] { width: 16px; }' in css


def test_every_content_block_is_a_flat_sheet_and_only_the_wall_keeps_a_frame(page):
    """Người dùng thấy thẻ bo góc ở mọi trang và mọi vai trò: nay .card là phiếu phẳng (vạch đậm phía trên, không nền, không viền hộp)."""
    css = page[page.index("<style>"): page.index("</style>")]
    assert re.search(r"\.card \{ background: transparent; border: 0; border-top: 2px solid var\(--ink\); border-radius: var\(--r-panel\);", css)
    assert "background: var(--surface); border: 1px solid var(--border); border-radius: var(--r-panel)" not in css
    framed = re.findall(r"(\.card[^{]*)\{[^}]*border: 1px solid", css)
    assert framed == [".card.wall "]                                                           # chỉ bức tường tủ (vật thể chính) có khung
    html, _ = split(page)
    assert "box-shadow: 0 1px 3px" not in css and "box-shadow: 0 2px" not in css           # không đổ bóng mềm dưới khối


def test_the_recipient_page_leads_with_a_large_otp_field(page):
    css = page[page.index("<style>"): page.index("</style>")]
    assert re.search(r"#mp-otp \{ font: 600 26px/1 var\(--mono\); letter-spacing: \.38em;", css)
    assert "#my .card h2 { font-size: 20px; }" in css


def test_the_biometric_notice_sits_next_to_the_consent_boxes_and_exposes_no_internals(page):
    html, _ = split(page)
    assert "Về dữ liệu sinh trắc" not in html                                              # không còn thẻ riêng ở tab Khuôn mặt
    for leaked in ("FACE_ENABLED", "ảnh in có thể đánh lừa", "sai 5 lần khóa 15 phút", "hiệu lực 2 phút"):
        assert leaked not in html, leaked                                                   # thông số bảo mật và cấu hình không hiện cho người dùng
    for note, consent in (("fs-note", "fs-consent"), ("fe-note", "fe-consent")):
        a, b = html.index(f'id="{note}"'), html.index(f'id="{consent}"')
        assert 0 < b - a < 400 and "không lưu ảnh" in html[a:b] and "xóa bất cứ lúc nào" in html[a:b]
