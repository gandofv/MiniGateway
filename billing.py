from contextlib import contextmanager, closing
from fastapi import HTTPException
import sqlite3, time, re, os
from decimal import Decimal

# USD nanodollars; CNY millionths. All ledger rounding uses integers.
CNY = 10**6


def micro(n):
    if not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,6})?", str(n)):
        raise HTTPException(400, "金额格式错误")
    v = int(Decimal(str(n)) * CNY)
    if v > 10000 * CNY:
        raise HTTPException(400, "金额过大")
    return v


def setup(sql, file):
    global dbfile
    dbfile = file
    sql("PRAGMA journal_mode=WAL")
    for table, cols in [
        ("keys", {"password": "TEXT"}),
        (
            "ledger",
            dict(
                hold_cny="INTEGER DEFAULT 0",
                factor="INTEGER DEFAULT 0",
                nonce="TEXT",
                unit="TEXT",
                counts="TEXT",
            ),
        ),
    ]:
        existing = {r["name"] for r in sql("PRAGMA table_info(" + table + ")")}
        for col, kind in cols.items():
            if col not in existing:
                sql("ALTER TABLE " + table + " ADD COLUMN " + col + " " + kind)
    sql("CREATE UNIQUE INDEX IF NOT EXISTS once_only ON ledger(uid,nonce)")
    sql("CREATE INDEX IF NOT EXISTS acct ON ledger(uid,ts)")
    sql(
        "CREATE TABLE IF NOT EXISTS funds(id INTEGER PRIMARY KEY,ts INTEGER,uid INTEGER,amount INTEGER,kind TEXT,ref TEXT UNIQUE NOT NULL)"
    )
    sql("CREATE INDEX IF NOT EXISTS money_user ON funds(uid)")
    for op in ("UPDATE", "DELETE"):
        sql(
            f"CREATE TRIGGER IF NOT EXISTS block_{op} BEFORE {op} ON funds BEGIN SELECT RAISE(ABORT,'append only');END"
        )


@contextmanager
def tx():
    with closing(sqlite3.connect(dbfile, timeout=3)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        yield db


def funds(db, uid):
    total, held = db.execute(
        "SELECT (SELECT coalesce(sum(amount),0) FROM funds WHERE uid=?),(SELECT coalesce(sum(hold_cny),0) FROM ledger WHERE uid=? AND charged IS NULL)",
        (uid, uid),
    ).fetchone()
    return total, held


def snapshot(uid):
    with closing(sqlite3.connect(dbfile)) as db:
        t, h = funds(db, uid)
        return dict(balance=t / CNY, frozen=h / CNY, spendable=(t - h) / CNY)


def reference(value):
    if not isinstance(value, str) or not re.fullmatch("[A-Za-z0-9_.:-]{8,100}", value):
        raise HTTPException(400, "需要 8–100 位唯一业务编号 Idempotency-Key")
    return value


def change(uid, data):
    amt = micro(data.get("amount"))
    kind = data.get("kind")
    ref = "manual:" + reference(data.get("ref"))
    if not amt or amt % 10000 or kind not in ("充值", "退款"):
        raise HTTPException(400, "按分输入正金额")
    if kind == "退款":
        amt = -amt
    with tx() as db:
        if not db.execute(
            "SELECT id FROM keys WHERE id=? AND active!=0", (uid,)
        ).fetchone():
            raise HTTPException(404)
        if db.execute("SELECT 1 FROM funds WHERE ref=?", (ref,)).fetchone():
            raise HTTPException(409, "流水号已使用")
        t, h = funds(db, uid)
        if amt < 0 and t - h + amt < 0:
            raise HTTPException(409, "可退款余额不足")
        db.execute(
            "INSERT INTO funds(ts,uid,amount,kind,ref) VALUES(unixepoch(),?,?,?,?)",
            (uid, amt, kind, ref),
        )
    return snapshot(uid)


def price(cost, factor):
    return (cost * factor + 10**9 - 1) // 10**9


def settle(db, entry, cost, manual=False, rid="", counts="", released=False):
    state = "review" if manual else "open"
    row = db.execute(
        "SELECT * FROM ledger WHERE id=? AND state=?", (entry, state)
    ).fetchone()
    if not row:
        raise HTTPException(409, "已处理或不存在")
    debit = 0 if cost is None else min(price(cost, row["factor"]), row["hold_cny"])
    # No overdrafts: the operator absorbs unexpected excess.
    if debit:
        db.execute(
            "INSERT INTO funds(ts,uid,amount,kind,ref) VALUES(unixepoch(),?,?,'消费',?)",
            (row["uid"], -debit, "usage:" + str(entry)),
        )
    if manual:
        db.execute(
            "INSERT INTO events VALUES(unixepoch(),?,?)",
            ("核销 #" + str(entry), row["uid"]),
        )
    db.execute(
        "UPDATE ledger SET charged=?,state=?,request_id=?,counts=? WHERE id=?",
        (
            cost,
            (
                "released"
                if released
                else ("manual" if manual else ("review" if cost is None else "done"))
            ),
            row["request_id"] if manual else rid,
            row["counts"] if manual else counts,
            entry,
        ),
    )


def archive(uid):
    with tx() as db:
        if (
            any(funds(db, uid))
            or db.execute(
                "SELECT 1 FROM ledger WHERE uid=? AND charged IS NULL", (uid,)
            ).fetchone()
        ):
            raise HTTPException(409, "请先核算并退清余额")
        db.execute(
            "UPDATE keys SET active=0,name=NULL,digest=NULL,password=NULL WHERE id=?",
            (uid,),
        )


def report():
    with closing(sqlite3.connect(dbfile)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        rows = db.execute(
            """SELECT charged,unit,coalesce(-f.amount,0) revenue FROM ledger l LEFT JOIN funds f ON f.ref='usage:'||l.id
        WHERE l.ts>=unixepoch('now','start of month') AND charged IS NOT NULL AND unit IS NOT NULL"""
        )
        cost = income = 0
        import json

        for row in rows:
            income += row["revenue"]
            cost += price(row["charged"], json.loads(row["unit"])["fx"])
        balances = db.execute("SELECT coalesce(sum(amount),0) FROM funds").fetchone()[0]
        return dict(
            income=income / CNY,
            cost=cost / CNY,
            margin=(income - cost) / CNY,
            balances=balances / CNY,
        )
