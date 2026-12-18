"""Single-process upstream circuit and optional metadata-only webhook."""

import time, asyncio, os, logging, httpx
from fastapi import HTTPException

until = 0
failures = 0
pending = set()
hook = os.getenv("ALERT_URL", "")
if hook and not hook.startswith("https://"):
    raise ValueError("ALERT_URL requires HTTPS")


def before():
    if time.monotonic() < until:
        raise HTTPException(503, "上游暂时不可用，稍后重试")


async def notify():
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=5) as c:
            r = await c.post(
                hook,
                json={
                    "service": "MiniGateway",
                    "event": "upstream_unavailable",
                    "time": int(time.time()),
                },
            )
            r.raise_for_status()
    except httpx.HTTPError:
        logging.warning("Alert delivery failed")


def record(status):
    global failures, until
    if status == 200:
        failures = 0
    if status not in (429, 502, 503, 504):
        return
    failures += 1
    if failures >= 5 and time.monotonic() >= until:
        failures = 0
        until = time.monotonic() + 60
        logging.error("Upstream circuit open for 60 seconds")
        if hook:
            task = asyncio.create_task(notify())
            pending.add(task)
            task.add_done_callback(pending.discard)
