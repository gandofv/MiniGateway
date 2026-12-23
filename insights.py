"""Cash amounts in millionths of CNY. Group by request start (UTC)."""
import json
import sqlite3
import time
from contextlib import closing
from datetime import date, timedelta

import billing


def overview(period, uid=None):
    today = int(time.time() // 86400)
    epoch = date(1970, 1, 1)
    current = epoch + timedelta(days=today)
    days = current.day if period == "month" else int(period)
    start = today + 1 - days
    admin = uid is None

    def bucket(label):
        data = dict(label=label, requests=0, amount=0, tokens=0)
        if admin:
            data.update(cost=0, profit=0)
        return data

    trend = [bucket(str(epoch + timedelta(days=n))) for n in range(start, today + 1)]
    total, models, members = bucket("合计"), {}, {}
    pending = held = 0
    query = """SELECT l.uid,l.ts,l.unit,l.charged,l.hold_cny,l.counts,k.name,
               coalesce(-f.amount,0) AS debit
         FROM ledger l LEFT JOIN keys k ON k.id=l.uid
         LEFT JOIN funds f ON f.ref='usage:'||l.id AND f.uid=l.uid AND f.kind='消费'
         WHERE l.ts>=? AND l.ts<? AND l.unit IS NOT NULL AND l.state!='released'"""
    args = [start * 86400, (today + 1) * 86400]
    if not admin:
        query += " AND l.uid=?"
        args.append(uid)
    with closing(sqlite3.connect(billing.dbfile)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for row in db.execute(query, args):
            if row["charged"] is None:
                pending += 1
                held += row["hold_cny"]
                continue
            unit = json.loads(row["unit"])
            model = unit["model"]
            debit = row["debit"]
            tokens = sum(json.loads(row["counts"] or "{}").values())
            if model not in models:
                models[model] = bucket(model)
            groups = [total, trend[row["ts"] // 86400 - start], models[model]]
            if admin:
                key = row["uid"]
                if key not in members:
                    members[key] = bucket(row["name"] or f"已移除 #{key}")
                groups.append(members[key])
                cost = billing.price(row["charged"], unit["fx"])
            for group in groups:
                group["requests"] += 1
                group["tokens"] += tokens
                group["amount"] += debit
                if admin:
                    group["cost"] += cost
                    group["profit"] += debit - cost
        result = dict(total=total, trend=trend, pending=pending, held=held,
                      models=sorted(models.values(), key=lambda g: -g["amount"]))
        if admin:
            result["members"] = sorted(members.values(), key=lambda g: -g["amount"])
        else:
            balance, frozen = billing.funds(db, uid)
            result["available"] = balance - frozen
        return result
