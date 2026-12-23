"""Read-only comparison, accepts a normalized provider CSV for one complete UTC day."""

import csv, os, sqlite3, sys
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal


def compare(db, day, source):
    start = int(
        datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    )
    vendor = {}
    for r in csv.DictReader(source):
        key = r["request_id"].strip()
        if not key or key in vendor:
            raise ValueError("Missing or duplicate provider request_id")
        amount = Decimal(r["cost_usd"])
        if not amount.is_finite() or amount < 0:
            raise ValueError("Bad cost")
        vendor[key] = amount
    issues = []
    count = 0
    for entry, key, cost in db.execute(
        "SELECT id,request_id,charged FROM ledger WHERE ts>=? AND ts<? AND state!='released' ORDER BY id",
        (start, start + 86400),
    ):
        count += 1
        external = vendor.pop(key, None)
        internal = None if cost is None else Decimal(cost) / 10**9
        if external is None or internal is None or internal != external:
            issues.append(
                dict(
                    entry=entry,
                    request_id=key,
                    local_usd=internal,
                    provider_usd=external,
                )
            )
    for key, amount in vendor.items():
        issues.append(
            dict(entry=None, request_id=key, local_usd=None, provider_usd=amount)
        )
    return dict(requests=count, differences=issues)


if __name__ == "__main__":
    import json

    day, fn = sys.argv[1:]
    file = Path(os.getenv("DATA_DIR", "data")) / "gateway.db"
    with closing(
        sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db, open(fn, encoding="utf-8-sig") as f:
        report = compare(db, day, f)
        print(json.dumps(report, default=str, indent=2))
        sys.exit(1 if report["differences"] else 0)
