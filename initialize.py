import os, json, secrets, getpass, pyotp
from pathlib import Path
from argon2 import PasswordHasher
from cryptography.fernet import Fernet


def setup():
    base = Path(os.getenv("CONFIG_DIR", "private"))
    base.mkdir(mode=0o700, exist_ok=True)
    auth = base / "auth.json"
    if auth.exists():
        raise SystemExit("已有管理员配置，取消覆盖")
    password = getpass.getpass("设置管理员密码（至少 14 位）: ")
    if not 14 <= len(password) <= 128 or password != getpass.getpass("再次输入: "):
        raise SystemExit("两次密码不同或长度不符")
    seed = pyotp.random_base32()
    print(
        "请在身份验证器中手动添加 MiniGateway，选择基于时间的验证码。绑定密钥仅显示一次，请勿分享。\n",
        seed,
    )
    if not pyotp.TOTP(seed).verify(input("输入 6 位动态码: ").strip()):
        raise SystemExit("验证失败，请重新初始化")

    def write(path, value):
        with os.fdopen(
            os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
        ) as f:
            f.write(value)

    if not (base / "backup.key").exists():
        write(base / "backup.key", Fernet.generate_key().decode())
    write(auth, json.dumps(dict(password=PasswordHasher().hash(password), seed=seed)))
    print("初始化完成。请单独离线保管 private 下的配置和备份密钥。")


if __name__ == "__main__":
    setup()
