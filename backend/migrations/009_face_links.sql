-- Hai tài khoản của CÙNG MỘT NGƯỜI (ví dụ quản trị viên cũng nhận hàng): mặc định một khuôn mặt chỉ gắn với một tài khoản,
-- ADMIN khai báo rõ từng cặp (nhập lại mật khẩu, có nhật ký) thì cặp đó mới được dùng chung khuôn mặt.
-- Cặp đã khai báo cũng bị chặn tạo đơn giá trị cao cho nhau (không tự gửi hàng cho mình rồi tự lấy).
CREATE TABLE face_links (
    user_a     UUID NOT NULL REFERENCES users ON DELETE CASCADE,
    user_b     UUID NOT NULL REFERENCES users ON DELETE CASCADE,
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_a, user_b),
    CHECK (user_a < user_b)
);
