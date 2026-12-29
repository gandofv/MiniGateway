from typing import Literal
import insights
import re
import monitor
import anyio
import logging
from starlette.concurrency import run_in_threadpool
import fcntl
import os, sqlite3, secrets, hashlib, time, asyncio, json
from contextlib import asynccontextmanager, closing
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import FileResponse, StreamingResponse, Response
import httpx

root = Path(__file__).parent
folder = Path(os.getenv("DATA_DIR", root / "data"))
folder.mkdir(exist_ok=True, mode=0o700)
dbfile = folder / "gateway.db"
instance_lock = (folder / ".gateway.lock").open("a")
try:
    fcntl.flock(instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise RuntimeError("Another gateway instance already owns this database")
import security, billing
from security import digest, credential

url = os.getenv("MESSAGES_URL", "")
model = os.getenv("MODEL", "local-demo")
secret = os.getenv("MODEL_KEY", "")
if url and (
    not url.startswith("https://") or not secret or not model or model == "local-demo"
):
    raise RuntimeError("Set HTTPS MESSAGES_URL, MODEL and MODEL_KEY together")
if not url:
    model = "local-demo"


def sql(query, args=()):
    with closing(sqlite3.connect(dbfile)) as db:
        db.row_factory = sqlite3.Row
        with db:
            return [dict(row) for row in db.execute(query, args)]


sql(
    "CREATE TABLE IF NOT EXISTS keys(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE,digest TEXT UNIQUE,cap INTEGER,active INTEGER DEFAULT 1)"
)
sql(
    "CREATE TABLE IF NOT EXISTS logs(uid INTEGER,ts INTEGER,status INTEGER,ms INTEGER,tokens INTEGER)"
)
sql("CREATE INDEX IF NOT EXISTS by_user ON logs(uid,ts)")
busy = {}
unsettled = set()


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(90, connect=10),
        limits=httpx.Limits(max_connections=12),
        trust_env=False,
    ) as client:
        app.state.client = client
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


from decimal import Decimal
from datetime import datetime, timezone

# Ledger entries are integer nanodollars. Prices are USD per million tokens.
USD = 10**9


def number(name, default, unit):
    d = Decimal(os.getenv(name) or default) * unit
    if not d.is_finite() or d <= 0 or d != int(d) or d > 10000 * unit:
        raise RuntimeError("Invalid value for " + name)
    return int(d)


inrate = number("INPUT_PRICE", "0" if url else "3", 1000)
outrate = number("OUTPUT_PRICE", "0" if url else "15", 1000)
monthly = number("MEMBER_MONTH", "36", USD)
daily = number("MEMBER_DAY", "3", USD)
pool = number("POOL_MONTH", "180", USD)
sql("""CREATE TABLE IF NOT EXISTS ledger(
id INTEGER PRIMARY KEY,uid INTEGER,ts INTEGER,reserved INTEGER,charged INTEGER,
state TEXT, request_id TEXT)""")
sql("CREATE INDEX IF NOT EXISTS ltime ON ledger(ts)")
billing.setup(sql, dbfile)
app.add_middleware(security.Headers)
owner, user = security.install(app, sql)
sql("UPDATE ledger SET state='review' WHERE state='open'")
fx = number("CNY_PER_USD", "0" if url else "7.2", 1000000)
markup = number("MARKUP", "0" if url else "1.35", 1000000)
factor = fx * markup // 1000000
if not 1 <= factor <= 1000 * 1000000:
    raise RuntimeError("Check currency settings")
cache_read = number("CACHE_READ_PRICE", str(Decimal(inrate) / 1000), 1000)
cache_write = number("CACHE_WRITE_PRICE", str(Decimal(inrate) / 1000), 1000)
rates = dict(
    input_tokens=inrate,
    output_tokens=outrate,
    cache_read_input_tokens=cache_read,
    cache_creation_input_tokens=cache_write,
)


# One trusted Messages endpoint. Never accept an upstream URL or price from members.
def catalogue():
    options = {model: rates}
    if not url:
        return {model: rates, "code-demo": rates}
    for name, price in json.loads(os.environ.get("EXTRA_MODELS") or "{}").items():
        if not re.fullmatch(r"[a-zA-Z0-9._:-]{1,96}", name) or name in options:
            raise ValueError("Invalid or duplicate model ID")
        values = {}
        for k in rates:
            value = (
                price.get(k, price["input_tokens"])
                if k.startswith("cache_")
                else price[k]
            )
            x = Decimal(str(value)) * 1000
            if not (0 < x <= 10000000 and x == int(x)):
                raise ValueError("Invalid model price")
            values[k] = int(x)
        options[name] = values
    return options


options = catalogue()
if not re.fullmatch(r"[a-zA-Z0-9._:-]{1,96}", model):
    raise ValueError("Invalid MODEL")
sql(
    """CREATE TABLE IF NOT EXISTS performance(entry INTEGER PRIMARY KEY,model TEXT,ts INTEGER,status INTEGER,first_ms INTEGER,total_ms INTEGER)"""
)
sql("CREATE INDEX IF NOT EXISTS perf_window ON performance(model,ts)")


@app.get("/v1/models")
def models(u=Depends(user)):
    data = []
    for name, prices in options.items():
        sample = sql(
            """SELECT count(*) samples, sum(status=200) completed,
        round(avg(CASE WHEN status=200 THEN first_ms END)) first_ms
        FROM performance WHERE model=? AND ts>=unixepoch()-86400 AND status!=499""",
            (name,),
        )[0]
        days = sql(
            "SELECT ts/86400 day,count(*) samples,sum(status=200) completed FROM performance WHERE model=? AND ts >= (unixepoch()/86400-6)*86400 AND status!=499 GROUP BY day",
            (name,),
        )
        data.append(
            dict(
                id=name,
                type="model",
                display_name=name,
                paused=monitor.paused(name),
                days=days,
                prices={k: v * factor / 1e9 if url else 0 for k, v in prices.items()},
                **sample,
            )
        )
    return dict(
        day=int(time.time() // 86400),
        sdk_ids=os.getenv("ALLOW_SDK_IDS") == "1",
        data=data,
        has_more=False,
        first_id=model,
        last_id=data[-1]["id"],
        paused=monitor.paused(),
        demo=not url,
    )


@app.get("/v1/receipts")
def receipts(nonce: str | None = None, u=Depends(user)):
    rows = sql(
        """SELECT l.id,l.ts,l.nonce,l.state,l.unit,l.counts,l.hold_cny,
    coalesce(-f.amount,0) amount,p.status,p.first_ms,p.total_ms
    FROM ledger l LEFT JOIN funds f ON f.ref='usage:'||l.id
    LEFT JOIN performance p ON p.entry=l.id
    WHERE l.uid=? AND (? IS NULL OR l.nonce=?) ORDER BY l.id DESC LIMIT 50""",
        (u["id"], nonce, nonce),
    )
    for r in rows:
        r["model"] = json.loads(r.pop("unit") or "{}").get("model", "—")
        r["counts"] = json.loads(r.get("counts") or "{}")
        r["amount"] /= billing.CNY
        r["held"] = (
            r.pop("hold_cny") / billing.CNY if r["state"] in ("open", "review") else 0
        )
        r.pop("hold_cny", None)
    return rows


@app.get("/render.js")
def render_js():
    return FileResponse(root / "render.js", media_type="application/javascript")


def balances(db, uid, ts):
    month = int(
        datetime.fromtimestamp(ts, timezone.utc)
        .replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )
    day = ts // 86400 * 86400
    paid, hold, today, total = db.execute(
        """SELECT
    coalesce(sum(CASE WHEN uid=? THEN charged END),0),
    coalesce(sum(CASE WHEN uid=? AND charged IS NULL THEN reserved END),0),
    coalesce(sum(CASE WHEN uid=? AND ts>=? THEN coalesce(charged,reserved) END),0),
    coalesce(sum(coalesce(charged,reserved)),0) FROM ledger WHERE ts>=?""",
        (uid, uid, uid, day, month),
    ).fetchone()
    return paid, hold, today, total


for col in ("daily", "monthly"):
    if col not in [r["name"] for r in sql("PRAGMA table_info(keys)")]:
        sql("ALTER TABLE keys ADD COLUMN " + col + " INTEGER")


def limits(db, uid):
    row = db.execute("SELECT daily, monthly FROM keys WHERE id=?", (uid,)).fetchone()
    return (row[0] or daily, row[1] or monthly) if row else (daily, monthly)


def wallet(uid):
    with closing(sqlite3.connect(dbfile)) as db:
        daily, monthly = limits(db, uid)
        paid, hold, today, total = balances(db, uid, int(time.time()))
    data = dict(
        paid=paid / USD,
        hold=hold / USD,
        today=today / USD,
        monthly=monthly / USD,
        daily=daily / USD,
        available=max(0, min(monthly - paid - hold, daily - today, pool - total)) / USD,
    )
    if uid == 0:
        data.update(pool=pool / USD, total=total / USD)
    return {"wallet": data, "cash": billing.snapshot(uid)}


def reserve(uid, ts, amount, keyhash=None, nonce=None, session=None, chosen=None):
    with billing.tx() as db:
        if uid:
            account = db.execute(
                "SELECT cap,digest FROM keys WHERE id=? AND active=1", (uid,)
            ).fetchone()
            if (
                not account
                or (keyhash and account["digest"] != keyhash)
                or (
                    not keyhash
                    and not db.execute(
                        "SELECT uid FROM sessions WHERE token=? AND uid=? AND expires>unixepoch()",
                        (session, uid),
                    ).fetchone()
                )
            ):
                raise HTTPException(401, "凭据已失效")
            if (
                nonce
                and db.execute(
                    "SELECT 1 FROM ledger WHERE uid=? AND nonce=?", (uid, nonce)
                ).fetchone()
            ):
                raise HTTPException(409, "重复请求，本次没有再次调用模型")
            if (
                db.execute(
                    "SELECT count(*) FROM ledger WHERE uid=? AND ts>=?",
                    (uid, ts // 86400 * 86400),
                ).fetchone()[0]
                >= account["cap"]
            ):
                raise HTTPException(429, "今日次数已用完")
            for seconds, maximum in [(60, 20), (3600, 300)]:
                if (
                    db.execute(
                        "SELECT count(*) FROM ledger WHERE uid=? AND ts>?",
                        (uid, ts - seconds),
                    ).fetchone()[0]
                    >= maximum
                ):
                    raise HTTPException(429, "请求过于频繁")
        daily, monthly = limits(db, uid)
        paid, hold, today, total = balances(db, uid, ts)
        if amount > min(monthly - paid - hold, daily - today, pool - total):
            raise HTTPException(429, "超出个人或团队预算")
        frozen = billing.price(amount, factor) if url else 0
        t, h = billing.funds(db, uid)
        if frozen > t - h:
            raise HTTPException(402, "余额不足，请减少上下文或输出上限")
        return db.execute(
            "INSERT INTO ledger(uid,ts,reserved,state,hold_cny,factor,nonce,unit) VALUES(?,?,?,'open',?,?,?,?)",
            (
                uid,
                ts,
                amount,
                frozen,
                factor,
                nonce,
                json.dumps(
                    dict(
                        model=chosen or model,
                        rates=options[chosen or model],
                        fx=fx,
                        markup=markup,
                    )
                ),
            ),
        ).lastrowid


@app.post("/admin/keys/{uid}/funds", dependencies=[Depends(owner)])
def adjust(uid: int, data: dict):
    return billing.change(uid, data)


def history(uid):
    return sql(
        "SELECT ts,amount/1e6 amount,kind,ref FROM funds WHERE uid=? ORDER BY id DESC LIMIT 100",
        (uid,),
    )


@app.get("/admin/keys/{uid}/funds", dependencies=[Depends(owner)])
def records(uid: int):
    return history(uid)


@app.get("/v1/funds")
def mine(u=Depends(user)):
    return history(u["id"])


@app.get("/admin/events", dependencies=[Depends(owner)])
def events():
    return sql("SELECT * FROM events ORDER BY rowid DESC LIMIT 100")


def newpassword():
    return secrets.token_urlsafe(16)


@app.post("/admin/keys/{uid}/password", dependencies=[Depends(owner)])
def reset(uid: int):
    pw = newpassword()
    if not sql(
        "UPDATE keys SET password=? WHERE id=? AND active!=0 RETURNING id",
        (security.ph.hash(pw), uid),
    ):
        raise HTTPException(404)
    return {"password": pw}


@app.post("/auth/password")
def password(req: Request, data: dict, u=Depends(user)):
    security.browser(req)
    if credential(req):
        raise HTTPException(403)
    pw = data.get("password")
    if not isinstance(pw, str) or not 12 <= len(pw) <= 128:
        raise HTTPException(400, "请输入12至128位密码")
    old = sql("SELECT password FROM keys WHERE id=?", (u["id"],))[0]["password"]
    security.throttle(("password", u["id"]), 5, 300)
    try:
        security.ph.verify(old, str(data.get("old", "")))
    except security.VerificationError:
        raise HTTPException(401, "原密码错误")
    if not sql(
        "UPDATE keys SET password=? WHERE id=? AND password=? RETURNING id",
        (security.ph.hash(pw), u["id"], old),
    ):
        raise HTTPException(409)
    return {"ok": True}


@app.get("/admin/review", dependencies=[Depends(owner)])
def review():
    return sql(
        "SELECT id,uid,ts,reserved/1e9 amount,request_id FROM ledger WHERE state='review' ORDER BY id DESC LIMIT 100"
    )


@app.post("/admin/review/{entry}", dependencies=[Depends(owner)])
def reconcile(entry: int, data: dict):
    try:
        amount = Decimal(str(data["amount"])) * USD
        if (
            not amount.is_finite()
            or not 0 <= amount <= 10000 * USD
            or amount != int(amount)
        ):
            raise ValueError
    except (KeyError, ValueError, ArithmeticError):
        raise HTTPException(400, "金额无效")
    with billing.tx() as db:
        billing.settle(db, entry, int(amount), manual=True)
    return {"ok": True}


def usage(uid):
    return sql(
        "SELECT count(*) calls,coalesce(sum(tokens),0) tokens,coalesce(sum(status>=400),0) errors FROM logs WHERE uid=? AND ts>=?",
        (uid, int(time.time() // 86400) * 86400),
    )[0]


@app.get("/")
def home():
    return FileResponse(root / "index.html")


@app.get("/member.js")
def memberjs():
    return FileResponse(root / "member.js", media_type="application/javascript")


@app.get("/admin.js")
def adminjs():
    return FileResponse(root / "admin.js", media_type="application/javascript")


@app.get("/admin")
def admin_page():
    return FileResponse(root / "admin.html")


@app.get("/admin/summary", dependencies=[Depends(owner)])
def summary():
    day = int(time.time() // 86400)
    series = sql(
        "SELECT ts/86400 day,count(*) calls,sum(tokens) tokens,sum(status>=400) errors FROM logs WHERE ts>=? GROUP BY day",
        ((day - 6) * 86400,),
    )
    return dict(
        **wallet(0),
        series=series,
        accounting=billing.report(),
        breaker=bool(monitor.paused()),
        paused_models=[name for name in options if monitor.paused(name)],
        day=day,
        model=model,
        demo=not url,
        defaults=dict(daily=daily / USD, monthly=monthly / USD),
        pending=sql("SELECT count(*) n FROM ledger WHERE state='review'")[0]["n"],
    )


def price_limit(x):
    try:
        d = Decimal(str(x)) * USD
        if d.is_finite() and 0 < d <= 10000 * USD and d == int(d):
            return int(d)
    except ArithmeticError:
        pass
    raise HTTPException(400, "请填写有效的美元额度（大于 0，最多 10000）")


@app.patch("/admin/keys/{uid}", dependencies=[Depends(owner)])
def edit(uid: int, data: dict):
    change = {}
    if "active" in data:
        if type(data["active"]) != bool:
            raise HTTPException(400, "状态无效")
        change["active"] = 1 if data["active"] else 2
    if "cap" in data:
        if type(data["cap"]) != int or not 1 <= data["cap"] <= 10000:
            raise HTTPException(400, "每日次数须为 1 至 10000")
        change["cap"] = data["cap"]
    if "name" in data:
        if (
            not isinstance(data["name"], str)
            or not 1 <= len(data["name"].strip()) <= 32
        ):
            raise HTTPException(400, "名称无效")
        change["name"] = data["name"].strip()
    for k in ("daily", "monthly"):
        if k in data:
            change[k] = price_limit(data[k])
    if not change:
        raise HTTPException(400, "无有效修改")
    try:
        rows = sql(
            "UPDATE keys SET "
            + ",".join(k + "=?" for k in change)
            + " WHERE id=? AND active!=0 RETURNING id",
            (*change.values(), uid),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "名称已使用")
    if not rows:
        raise HTTPException(404, "成员不存在")
    return {"ok": True}


@app.post("/admin/keys/{uid}/rotate", dependencies=[Depends(owner)])
def rotate(uid: int):
    key = "mg-" + secrets.token_urlsafe(32)
    if not sql(
        "UPDATE keys SET digest=? WHERE id=? AND active!=0 RETURNING id",
        (digest(key), uid),
    ):
        raise HTTPException(404, "成员不存在")
    return {"key": key}


@app.get("/health")
def health():
    sql("SELECT 1 FROM keys LIMIT 1")
    if unsettled:
        raise HTTPException(503, "有请求无法写入结算记录")
    return {"ok": True}


@app.get("/v1/usage")
def info(u=Depends(user)):
    return dict(
        **u,
        **usage(u["id"]),
        **wallet(u["id"]),
        model=model,
        demo=not url,
        prices={k: v * factor / 1e9 if url else 0 for k, v in rates.items()},
    )


@app.get("/admin/keys", dependencies=[Depends(owner)])
def keys():
    return [
        dict(**k, **usage(k["id"]), **wallet(k["id"]))
        for k in sql("SELECT id,name,cap,active=1 enabled FROM keys WHERE active!=0")
    ]


@app.post("/admin/keys", dependencies=[Depends(owner)])
def create(data: dict):
    pw = newpassword()
    name, cap = data.get("name"), data.get("cap")
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 32
        or type(cap) != int
        or not 1 <= cap <= 10000
    ):
        raise HTTPException(400, "检查名称和每日次数")
    if sql("SELECT COUNT(*) n FROM keys WHERE active!=0")[0]["n"] >= 5:
        raise HTTPException(409, "最多启用五把成员密钥")
    key = "mg-" + secrets.token_urlsafe(32)
    try:
        created = sql(
            "INSERT INTO keys(name,digest,cap,daily,monthly,password) SELECT ?,?,?,?,?,? WHERE (SELECT COUNT(*) FROM keys WHERE active!=0)<5 RETURNING id",
            (
                name.strip(),
                digest(key),
                cap,
                price_limit(data["daily"]) if "daily" in data else None,
                price_limit(data["monthly"]) if "monthly" in data else None,
                security.ph.hash(pw),
            ),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "名称已使用")
    if not created:
        raise HTTPException(409, "最多启用五把成员密钥")
    return {"key": key, "password": pw}


@app.delete("/admin/keys/{uid}", dependencies=[Depends(owner)])
def revoke(uid: int):
    billing.archive(uid)
    return {"ok": True}


async def demo(body):
    answer = (
        "这是本地演示回复。你刚才发送了「"
        + body["messages"][-1]["content"][:80]
        + "」。\n\n你可以测试流式输出、停止生成和查看用量。接入模型后，这里会显示真实回答。"
    )
    if body["model"] == "code-demo":
        answer = "**代码演示 · Python**\n\n用集合记录已见元素，保持原来的顺序。\n\n```python\ndef unique(items):\n    seen = set()\n    for item in items:\n        if item not in seen:\n            seen.add(item)\n            yield item\n```\n\n平均时间复杂度为 **O(n)**。这是本地固定示例。"
    msg = dict(
        id="msg_" + secrets.token_hex(8),
        type="message",
        role="assistant",
        model=body["model"],
        usage={"input_tokens": 0, "output_tokens": 0},
        stop_reason=None,
        stop_sequence=None,
        content=[],
    )
    if not body.get("stream"):
        yield json.dumps(
            dict(msg, content=[dict(type="text", text=answer)], stop_reason="end_turn")
        ).encode()
        return

    def event(kind, **args):
        return f"event: {kind}\ndata: {json.dumps(dict(type=kind,**args))}\n\n".encode()

    yield event("message_start", message=msg)
    yield event(
        "content_block_start", index=0, content_block=dict(type="text", text="")
    )
    for i in range(0, len(answer), 3):
        await asyncio.sleep(0.045)
        yield event(
            "content_block_delta",
            index=0,
            delta=dict(type="text_delta", text=answer[i : i + 3]),
        )
    yield event("content_block_stop", index=0)
    yield event(
        "message_delta",
        delta=dict(stop_reason="end_turn", stop_sequence=None),
        usage=msg["usage"],
    )
    yield event("message_stop")


def valid_content(content, role):
    if isinstance(content, str):
        return True
    if not isinstance(content, list) or not content:
        return False
    for block in content:
        if not isinstance(block, dict):
            return False
        kind = block.get("type")
        if kind == "text" and isinstance(block.get("text"), str):
            continue
        if not url:
            return False
        if (
            role == "assistant"
            and kind == "tool_use"
            and isinstance(block.get("name"), str)
            and isinstance(block.get("id"), str)
            and isinstance(block.get("input"), dict)
        ):
            continue
        if (
            role == "user"
            and kind == "tool_result"
            and isinstance(block.get("tool_use_id"), str)
            and valid_content(block.get("content", ""), "result")
        ):
            continue
        if role == "assistant" and kind in ("thinking", "redacted_thinking"):
            continue
        return False
    return True


def upstream_headers(req):
    headers = {
        "x-api-key": secret,
        "anthropic-version": req.headers.get("anthropic-version", "2023-06-01"),
    }
    if req.headers.get("anthropic-beta"):
        headers["anthropic-beta"] = req.headers["anthropic-beta"]
    return headers


@app.post("/v1/messages")
async def messages(req: Request, u=Depends(user)):
    raw = bytearray()
    async for chunk in req.stream():
        raw.extend(chunk)
        if len(raw) > 1048576:
            raise HTTPException(413, "请求超过 1 MB")
    try:
        b = json.loads(raw)
        if not (
            isinstance(b, dict)
            and b.get("model") in options
            and type(b.get("stream", False)) == bool
        ):
            raise ValueError
        if not (type(b.get("max_tokens")) == int and 1 <= b["max_tokens"] <= 4096):
            raise ValueError
        if not (
            isinstance(b["messages"], list)
            and b["messages"]
            and all(
                m["role"] in ("user", "assistant")
                and valid_content(m["content"], m["role"])
                for m in b["messages"]
            )
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError, AssertionError, RecursionError):
        raise HTTPException(400, "请检查模型、文本消息及 max_tokens (1–4096)")
    if (
        not valid_content(b.get("system", ""), "system")
        or any(set(m) != {"role", "content"} for m in b["messages"])
        or type(b.get("temperature", 0)) not in (int, float)
        or not 0 <= b.get("temperature", 0) <= 1
    ):
        raise HTTPException(400, "请检查文本块、工具格式和温度参数")
    tools = b.get("tools", [])
    if not isinstance(tools, list) or not all(
        isinstance(t, dict)
        and t.get("type", "custom") == "custom"
        and isinstance(t.get("name"), str)
        and isinstance(t.get("input_schema"), dict)
        for t in tools
    ):
        raise HTTPException(400, "仅支持客户端定义的工具")
    if not url:
        if tools:
            raise HTTPException(400, "本地演示不调用工具")
        for m in b["messages"]:
            if isinstance(m["content"], list):
                m["content"] = "".join(x["text"] for x in m["content"])
    chosen = b["model"]
    prices = options[chosen]
    uid = u["id"]
    if unsettled:
        raise HTTPException(503, "账单服务暂不可用，未发起新请求")
    n = busy.get(uid, 0)
    if n >= 2 or sum(busy.values()) >= 10:
        raise HTTPException(429, "并发已达上限")
    key = req.headers.get("idempotency-key")
    if not key and credential(req) and os.getenv("ALLOW_SDK_IDS") == "1":
        key = secrets.token_hex(16)
    nonce = billing.reference(key)
    cap_in = len(raw) + 64 * len(b["messages"]) + 256
    ts = int(time.time())
    # Claim a slot BEFORE yielding. Admission and release are event-loop only.
    ticket = monitor.before(chosen) if url else None
    busy[uid] = n + 1
    try:
        entry = await run_in_threadpool(
            reserve,
            uid,
            ts,
            cap_in * max(v for k, v in prices.items() if k != "output_tokens")
            + b["max_tokens"] * prices["output_tokens"],
            digest(credential(req)) if credential(req) else None,
            nonce,
            digest(req.cookies.get("mg_u", "")),
            chosen,
        )
    except BaseException as exc:
        busy[uid] -= 1
        if ticket is not None:
            monitor.complete(chosen, ticket, None)
        if isinstance(exc, sqlite3.OperationalError):
            raise HTTPException(503, "账单服务繁忙，未调用模型，请稍后重试") from exc
        raise
    deadline = time.monotonic() + 300
    start = time.monotonic()
    first_ms = None
    ended = False
    output_final = False
    status = 499
    counts = {}
    upstream = None

    released = False
    retry_after = 0
    handed_off = False

    def persist(cost):
        elapsed = int((time.monotonic() - start) * 1000)
        rid = (
            (
                upstream.headers.get("request-id")
                or upstream.headers.get("x-request-id", "")
            )[:100]
            if upstream is not None
            else ""
        )
        with billing.tx() as db:
            db.execute(
                "INSERT INTO performance VALUES(?,?,?,?,?,?)",
                (entry, chosen, ts, status, first_ms, elapsed),
            )
            billing.settle(
                db, entry, cost, rid=rid, counts=json.dumps(counts), released=released
            )
            db.execute(
                "INSERT INTO logs VALUES(?,?,?,?,?)",
                (uid, ts, status, elapsed, sum(counts.values())),
            )

    async def finish():
        cost = None
        if released or not url:
            cost = 0
        elif (
            (status == 200 or (stream and status == 499 and ended))
            and (not stream or (ended and output_final))
            and "input_tokens" in counts
            and "output_tokens" in counts
        ):
            cost = sum(v * prices[k] for k, v in counts.items())
        try:
            with anyio.CancelScope(shield=True):
                if ticket is not None:
                    monitor.complete(
                        chosen,
                        ticket,
                        502 if cost is None and status == 200 else status,
                        retry_after,
                    )
                try:
                    if upstream is not None:
                        with anyio.move_on_after(3):
                            await upstream.aclose()
                except Exception:
                    logging.warning("Upstream close failed for entry %d", entry)
                try:
                    await run_in_threadpool(persist, cost)
                except sqlite3.OperationalError:
                    # A failed transaction rolls back. Retry the local transaction only.
                    await anyio.sleep(0.12)
                    await run_in_threadpool(persist, cost)
        except sqlite3.Error:
            # Stop admission until a restart moves the durable open row to review.
            unsettled.add(entry)
            logging.exception("Could not settle entry %d", entry)
            raise
        finally:
            busy[uid] -= 1

    def meter(line):
        nonlocal status, ended, output_final, first_ms
        try:
            obj = json.loads(line)
            if first_ms is None and obj.get("delta", {}).get("text"):
                first_ms = int((time.monotonic() - start) * 1000)
            if obj.get("type") == "error":
                status = 502
            usage_obj = obj.get("message", obj).get("usage", {})
            if obj.get("type") == "message_stop":
                ended = True
            if (
                obj.get("type") == "message_delta"
                and type(usage_obj.get("output_tokens")) == int
                and usage_obj["output_tokens"] >= 0
            ):
                output_final = True
            for k in (
                "input_tokens",
                "output_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            ):
                if type(usage_obj.get(k)) == int and 0 <= usage_obj[k] <= 100000000:
                    counts[k] = max(counts.get(k, 0), usage_obj[k])
        except (ValueError, AttributeError, TypeError):
            pass

    stream = b.get("stream", False)
    try:
        if url:
            client = app.state.client
            payload = {
                k: b[k]
                for k in (
                    "model",
                    "messages",
                    "max_tokens",
                    "stream",
                    "system",
                    "temperature",
                    "tools",
                    "tool_choice",
                    "stop_sequences",
                    "top_p",
                    "top_k",
                    "thinking",
                    "output_config",
                    "metadata",
                    "cache_control",
                )
                if k in b
            }
            request = client.build_request(
                "POST",
                url,
                json=payload,
                headers=upstream_headers(req),
            )
            upstream = await asyncio.wait_for(
                client.send(request, stream=True), timeout=100
            )
            if upstream.status_code != 200 or (
                stream
                and "text/event-stream" not in upstream.headers.get("content-type", "")
            ):
                code = upstream.status_code
                # Only explicit pre-generation refusals are safe to release.
                released = code in (400, 401, 403, 404, 413, 422, 429)
                status = code if released else 502
                if code in (429, 503):
                    retry_after = monitor.retry_seconds(
                        upstream.headers.get("retry-after")
                    )
                if code == 429:
                    raise HTTPException(
                        429,
                        (
                            f"模型繁忙，约 {retry_after} 秒后可重试"
                            if retry_after
                            else "模型繁忙，请稍后重试"
                        ),
                        headers=(
                            {"Retry-After": str(retry_after)} if retry_after else None
                        ),
                    )
                if code in (400, 413, 422):
                    raise HTTPException(400, "模型不接受本次输入，请缩短内容或检查参数")
                raise HTTPException(502, "模型暂不可用，请切换模型或稍后再试")

            async def limited():
                total = 0
                it = upstream.aiter_bytes()
                while True:
                    try:
                        part = await asyncio.wait_for(
                            anext(it), max(0, deadline - time.monotonic())
                        )
                    except StopAsyncIteration:
                        return
                    total += len(part)
                    if total > 8 * 1024 * 1024:
                        raise httpx.ReadError("Response limit")
                    yield part

            source = limited()
        else:
            source = demo(b)
        if not stream:
            data = b"".join([c async for c in source])
            status = 200
            meter(data)
            # HTTP success alone does not prove a usable model response.
            # Unknown usage must stay reserved for reconciliation, not be
            # reported as a successful completion or charged speculatively.
            if url and (
                status != 200 or not {"input_tokens", "output_tokens"} <= counts.keys()
            ):
                status = 502
                raise HTTPException(502, "模型返回异常，费用待核算")
            return Response(
                data, media_type="application/json", headers={"Idempotency-Key": nonce}
            )
        handed_off = True
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        released = upstream is None
        status = 502
        raise HTTPException(502, "暂时无法连接模型，请稍后再试")
    except (httpx.HTTPError, TimeoutError):
        status = 502
        raise HTTPException(502, "模型服务暂时不可用")
    finally:
        if not handed_off:
            await finish()

    async def chunks():
        nonlocal status
        buf = b""
        try:
            async for c in source:
                lines = (buf + c).split(b"\n")
                buf = lines.pop()
                for line in lines:
                    if line.startswith(b"data:"):
                        meter(line[5:])
                yield c
            if buf.startswith(b"data:"):
                meter(buf[5:])
            if status == 499:
                complete = ended and (
                    not url or (
                        output_final and {"input_tokens", "output_tokens"} <= counts.keys()
                    )
                )
                status = 200 if complete else 502
                if status == 502:
                    # Headers are already committed. Emit an SSE error instead
                    # of silently closing a truncated or unmeterable stream.
                    yield b'\n\nevent: error\ndata: {"type":"error"}\n\n'
        except (httpx.HTTPError, TimeoutError):
            status = 502
            yield b'\n\nevent: error\ndata: {"type":"error"}\n\n'

    class Stream(StreamingResponse):
        async def __call__(self, *args, **kwargs):
            try:
                await super().__call__(*args, **kwargs)
            finally:
                await finish()

    return Stream(
        chunks(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "Idempotency-Key": nonce,
        },
    )


@app.get("/insights.js")
def insights_js():
    return FileResponse(root / "insights.js", media_type="application/javascript")


@app.get("/admin/insights", dependencies=[Depends(owner)])
def profit_overview(period: Literal["7", "30", "month"] = "month"):
    return insights.overview(period)


@app.get("/v1/insights")
def spending_overview(period: Literal["7", "30", "month"] = "month", u=Depends(user)):
    return insights.overview(period, u["id"])
