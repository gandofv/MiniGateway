import time, secrets, hashlib, sqlite3, os, json, threading, pyotp
from collections import deque
from pathlib import Path
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException, Request, Response

ph = PasswordHasher()
dummy = ph.hash(secrets.token_urlsafe(32))
config = Path(os.getenv("CONFIG_DIR", "private"))
auth = json.loads((config / "auth.json").read_text())
secure = os.getenv("LOCAL_HTTP") != "1"
attempts = {}
mutex = threading.Lock()
workers = threading.BoundedSemaphore(2)


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def credential(req):
    return req.headers.get("x-api-key") or req.headers.get(
        "authorization", ""
    ).removeprefix("Bearer ")


def throttle(key, limit, seconds):
    now = time.monotonic()
    with mutex:
        if len(attempts) > 4096:
            for k in list(attempts):
                if now - attempts[k][-1] > 900:
                    del attempts[k]
            if key not in attempts and len(attempts) > 4096:
                raise HTTPException(429, "稍后重试")
        q = attempts.setdefault(key, deque())
        while q and q[0] <= now - seconds:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "尝试过于频繁，请稍后重试")
        q.append(now)


def otp_step():
    return int(time.time() // 30)


def client(req):
    return req.client.host if req.client else "local"


def browser(req):
    if req.headers.get("x-mg") != "1" or req.headers.get(
        "sec-fetch-site", "same-origin"
    ) not in ("same-origin", "none"):
        raise HTTPException(403, "请从本站访问")


def install(app, sql):
    sql(
        "CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,uid INTEGER,expires INTEGER)"
    )
    sql("CREATE TABLE IF NOT EXISTS otp(step INTEGER PRIMARY KEY)")
    sql("CREATE TABLE IF NOT EXISTS events(ts INTEGER,action TEXT,uid INTEGER)")
    sql(
        """CREATE TRIGGER IF NOT EXISTS close_sessions AFTER UPDATE ON keys WHEN NEW.active!=1 OR NEW.password IS NOT OLD.password BEGIN DELETE FROM sessions WHERE uid=NEW.id; END"""
    )
    sql(
        """CREATE TRIGGER IF NOT EXISTS audit_edit AFTER UPDATE ON keys BEGIN INSERT INTO events VALUES(unixepoch(),CASE WHEN NEW.active=0 THEN '移除' WHEN NEW.active!=OLD.active THEN '更改状态' WHEN NEW.password IS NOT OLD.password THEN '重置密码' WHEN NEW.digest IS NOT OLD.digest THEN '重置密钥' ELSE '修改设置' END, NEW.id); END"""
    )
    sql(
        """CREATE TRIGGER IF NOT EXISTS audit_create AFTER INSERT ON keys BEGIN INSERT INTO events VALUES(unixepoch(),'创建账号',NEW.id); END"""
    )

    def session(req, admin):
        browser(req)
        val = digest(req.cookies.get("mg_a" if admin else "mg_u", ""))
        rows = sql(
            "SELECT uid FROM sessions WHERE token=? AND expires>unixepoch()", (val,)
        )
        if not rows or (rows[0]["uid"] == 0) != admin:
            raise HTTPException(401, "请重新登录")
        return rows[0]["uid"]

    def owner(req: Request):
        if credential(req):
            raise HTTPException(403, "仅管理员会话可用")
        session(req, True)

    def user(req: Request):
        throttle(("requests", client(req)), 240, 60)
        key = credential(req)
        if key:
            rows = sql(
                "SELECT id,name,cap FROM keys WHERE active=1 AND digest=?",
                (digest(key),),
            )
        else:
            if not req.cookies.get("mg_u"):
                raise HTTPException(401, "请登录")
            rows = sql(
                "SELECT id,name,cap FROM keys WHERE active=1 AND id=?",
                (session(req, False),),
            )
        if not rows:
            raise HTTPException(401, "密钥无效或账号暂停")
        if not key and req.headers.get("x-member") not in (None, str(rows[0]["id"])):
            raise HTTPException(409, "当前浏览器已切换账号，请刷新后再操作")
        return rows[0]

    @app.post("/admin/login")
    @app.post("/auth/login")
    def login(req: Request, res: Response, data: dict):
        browser(req)
        admin = req.url.path.startswith("/admin/")
        # Capture the accepted time window once, at entry. Password hashing may
        # cross a 30-second boundary; verify and consume the very same step.
        step = otp_step() if admin else None
        ip = client(req)
        throttle(("login", ip, admin), 12, 300)
        name = data.get("name", "")
        pw = data.get("password")
        if not isinstance(name, str) or not isinstance(pw, str) or len(pw) > 128:
            raise HTTPException(400, "输入无效")
        rows = (
            [dict(id=0, password=auth["password"])]
            if admin
            else sql(
                "SELECT id,password FROM keys WHERE name=? AND active=1",
                (name.strip(),),
            )
        )
        identity = rows[0] if rows else {}
        target = ("fail", ip, admin)
        with mutex:
            if (
                len(attempts.get(target, [])) >= 5
                and time.monotonic() - attempts[target][-1] < 300
            ):
                raise HTTPException(429, "请五分钟后再试")
        if not workers.acquire(False):
            raise HTTPException(429, "登录繁忙")
        try:
            try:
                valid = ph.verify(identity.get("password") or dummy, pw)
            except VerificationError:
                valid = False
        finally:
            workers.release()
        if admin and valid:
            code = str(data.get("code", ""))
            valid = (
                code.isascii()
                and code.isdigit()
                and len(code) == 6
                and secrets.compare_digest(
                    code, pyotp.TOTP(auth["seed"]).generate_otp(step)
                )
                and sql("INSERT OR IGNORE INTO otp VALUES(?) RETURNING step", (step,))
            )
        if not valid or not rows:
            throttle(target, 5, 300)
            raise HTTPException(401, "用户名、密码或动态码错误")
        with mutex:
            attempts.pop(target, None)
        raw = secrets.token_urlsafe(32)
        ttl = 3600 if admin else 28800
        sql("DELETE FROM sessions WHERE expires<=unixepoch()")
        if not sql(
            "INSERT INTO sessions SELECT ?,?,unixepoch()+? WHERE ?=0 OR EXISTS(SELECT 1 FROM keys WHERE id=? AND active=1 AND password=?) RETURNING uid",
            (
                digest(raw),
                identity["id"],
                ttl,
                identity["id"],
                identity["id"],
                identity["password"],
            ),
        ):
            raise HTTPException(401)
        res.set_cookie(
            "mg_a" if admin else "mg_u",
            raw,
            max_age=ttl,
            secure=secure,
            httponly=True,
            samesite="strict",
            path="/admin" if admin else "/",
        )
        return {"ok": True}

    @app.post("/admin/logout")
    @app.post("/auth/logout")
    def logout(req: Request, res: Response):
        browser(req)
        a = req.url.path.startswith("/admin/")
        cookie = "mg_a" if a else "mg_u"
        sql(
            "DELETE FROM sessions WHERE token=?", (digest(req.cookies.get(cookie, "")),)
        )
        res.delete_cookie(cookie, path="/admin" if a else "/")
        return {"ok": True}

    return owner, user


class Headers:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def wrapped(m):
            if m["type"] == "http.response.start":
                m["headers"].extend(
                    [
                        (b"cache-control", b"no-store"),
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
                        ),
                    ]
                )
            await send(m)

        if (
            scope["method"] in ("POST", "PATCH", "PUT")
            and scope["path"] != "/v1/messages"
        ):
            headers = dict(scope["headers"])
            if (
                not headers.get(b"content-length", b"").isdigit()
                or int(headers[b"content-length"]) > 16384
            ):
                return await Response(status_code=413)(scope, receive, wrapped)
        await self.app(scope, receive, wrapped)
