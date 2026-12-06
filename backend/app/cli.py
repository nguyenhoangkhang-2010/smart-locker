"""Lệnh quản trị:  python -m app.cli <lệnh>

  migrate                          áp dụng migrations/*.sql
  gen-jwt-keys                     tạo cặp khóa ES256 trong keys/
  create-user --phone --role ...   tạo người dùng (mật khẩu hỏi lúc chạy, không nằm trong lịch sử shell)
  reset-password --phone           đặt lại mật khẩu một tài khoản (mật khẩu mới hỏi lúc chạy; thu hồi mọi phiên cũ, xóa khóa đăng nhập)
  register-locker --id --name      thêm tủ + 8 ngăn (3 nhỏ, 3 vừa, 2 lớn); --lat/--lon để hiện trên bản đồ
  revoke-locker --id               thu hồi tủ bị đánh cắp (backend ngừng nhận dữ liệu của nó)
  seed-demo                        dữ liệu mẫu để xem dashboard (4 người dùng dùng chung một mật khẩu)
"""
import argparse
import getpass
import sys

from .config import BASE_DIR, settings


def gen_jwt_keys() -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    private = ec.generate_private_key(ec.SECP256R1())
    settings.jwt_private_key_file.parent.mkdir(parents=True, exist_ok=True)
    settings.jwt_private_key_file.write_bytes(private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    settings.jwt_public_key_file.write_bytes(private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    print(f"đã tạo {settings.jwt_private_key_file} và {settings.jwt_public_key_file}")
    print("khóa riêng KHÔNG được commit (keys/ đã nằm trong .gitignore)")


def reset_user_password(phone: str, password: str) -> str:
    """Đặt lại mật khẩu từ dòng lệnh (khi ADMIN quên mật khẩu và không còn ADMIN nào khác). Cùng yêu cầu mật khẩu như trên web, thu hồi mọi
    phiên đăng nhập cũ (token_epoch + 1, kiểm ở từng yêu cầu nên có hiệu lực ngay cả khi máy chủ đang chạy) và xóa khóa đăng nhập sai.
    Trả về vai trò của tài khoản; ném ValueError nếu không đặt được."""
    from . import security, state
    from .db import query
    from .kv import make_kv

    rows = query("SELECT user_id, role FROM users WHERE phone = %s AND active", (phone,))
    if not rows:
        raise ValueError("không có tài khoản đang hoạt động với số này")
    problem = security.password_problem(phone, password)
    if problem:
        raise ValueError(problem)
    query("UPDATE users SET pw_hash = %s, token_epoch = token_epoch + 1 WHERE user_id = %s",
          (security.hash_password(password), rows[0]["user_id"]))
    if state.kv is None:
        state.kv = make_kv(settings.redis_url)
    security.clear_login_failures(phone)
    security.audit(None, "password_reset_cli", None, None, phone)
    return rows[0]["role"]


def _utf8_output() -> None:
    """Console Windows hay dùng cp1252 và làm sập chương trình khi in tiếng Việt."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main() -> None:
    _utf8_output()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    sub.add_parser("gen-jwt-keys")
    user = sub.add_parser("create-user")
    user.add_argument("--phone", required=True)
    user.add_argument("--role", required=True, choices=["ADMIN", "OPERATOR", "SHIPPER", "CUSTOMER"])
    user.add_argument("--name")
    sub.add_parser("encrypt-face-vectors")
    demo = sub.add_parser("seed-demo")
    demo.add_argument("--reset", action="store_true", help="xóa đơn/sự kiện/cảnh báo cũ trước khi tạo")
    reset = sub.add_parser("reset-password")
    reset.add_argument("--phone", required=True)         # cố ý KHÔNG có --password: mật khẩu hỏi lúc chạy, không nằm trong lịch sử shell
    locker = sub.add_parser("register-locker")
    locker.add_argument("--id", required=True)
    locker.add_argument("--name", required=True)
    locker.add_argument("--address")
    locker.add_argument("--lat", type=float, help="vĩ độ (bản đồ dashboard)")
    locker.add_argument("--lon", type=float, help="kinh độ")
    locker.add_argument("--fingerprint", help="SHA-256 của chứng chỉ mTLS của tủ (tools/make_certs.py in ra)")
    revoke = sub.add_parser("revoke-locker")
    revoke.add_argument("--id", required=True)
    args = parser.parse_args()

    if args.cmd == "gen-jwt-keys":
        gen_jwt_keys()
    elif args.cmd == "migrate":
        from .db import migrate

        done = migrate()
        print("đã áp dụng:", ", ".join(done) if done else "không có gì mới")
    elif args.cmd == "create-user":
        from . import security
        from .db import query

        password = getpass.getpass("Mật khẩu (>= 8 ký tự): ")
        if len(password) < 8:
            sys.exit("mật khẩu quá ngắn")
        query("INSERT INTO users (phone, name, pw_hash, role) VALUES (%s, %s, %s, %s)",
              (args.phone, args.name, security.hash_password(password), args.role))
        print(f"đã tạo {args.role} {args.phone}")
    elif args.cmd == "reset-password":
        password = getpass.getpass("Mật khẩu mới (>= 8 ký tự): ")
        if getpass.getpass("Nhập lại mật khẩu mới: ") != password:
            sys.exit("hai lần nhập không khớp, không đổi gì")
        try:
            role = reset_user_password(args.phone, password)
        except ValueError as exc:
            sys.exit(str(exc))
        print(f"đã đặt lại mật khẩu cho {role} {args.phone}; mọi phiên đăng nhập cũ của tài khoản này đã bị thu hồi")
    elif args.cmd == "encrypt-face-vectors":
        from .services import face

        print(f"đã mã hóa {face.encrypt_legacy()} vector khuôn mặt cũ")
    elif args.cmd == "seed-demo":
        import os

        from . import demo

        password = os.environ.get("DEMO_PASSWORD") or getpass.getpass("Mật khẩu cho 4 người dùng mẫu (>= 8 ký tự): ")
        if len(password) < 8:
            sys.exit("mật khẩu quá ngắn")
        print("đã tạo:", demo.seed(password, reset=args.reset))
        print("đăng nhập bằng 0900000001 (ADMIN), ...02 (OPERATOR), ...03 (SHIPPER), ...04 (CUSTOMER)")
    elif args.cmd == "register-locker":
        from .services import lockers

        lockers.register_locker(args.id, args.name, address=args.address, lat=args.lat, lon=args.lon)
        if args.fingerprint:
            lockers.set_fingerprint(args.id, args.fingerprint)
        print(f"đã đăng ký tủ {args.id}")
    elif args.cmd == "revoke-locker":
        from .services import lockers

        if not lockers.revoke(args.id):
            sys.exit("không có tủ này hoặc đã thu hồi rồi")
        print(f"đã thu hồi {args.id}: backend bỏ qua mọi tin của nó.")
        print(f"để broker cũng chặn ở tầng TLS: python tools/make_certs.py --revoke {args.id}, rồi nạp lại Mosquitto")


if __name__ == "__main__":
    main()
