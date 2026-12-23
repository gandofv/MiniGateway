"""Single-process upstream circuit and optional metadata-only webhook."""

import time, asyncio, os, logging, httpx
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from math import ceil
from fastapi import HTTPException

until = 0
failures = 0
pending = set()
hook = os.getenv("ALERT_URL", "")
if hook and not hook.startswith("https://"):
    raise ValueError("ALERT_URL requires HTTPS")


@dataclass
class Circuit:
    failures: int = 0
    until: float = 0
    probing: bool = False
    generation: int = 0


circuits = {}


def retry_seconds(value):
    if not value:
        return 0
    try:
        delay = (
            int(value)
            if value.isdecimal()
            else ceil(parsedate_to_datetime(value).timestamp() - time.time())
        )
        return min(3600, max(1, delay))
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def paused(name=None):
    gate = circuits.get(name)
    return max(
        0,
        ceil(until - time.monotonic()),
        ceil(gate.until - time.monotonic()) if gate else 0,
        1 if gate and gate.probing else 0,
    )


def before(name=None):
    if time.monotonic() < until:
        raise HTTPException(
            503, "上游暂时不可用，稍后重试", headers={"Retry-After": str(paused())}
        )
    if name is None:
        return
    gate = circuits.setdefault(name, Circuit())
    delay = paused(name)
    if delay:
        raise HTTPException(
            503,
            f"该模型暂时不可用，请切换模型或 {delay} 秒后重试",
            headers={"Retry-After": str(delay)},
        )
    gate.probing = bool(gate.until)
    return gate.generation


def complete(name, generation, status, delay=0):
    # All mutations run on the event loop. Ignore late results from before a trip.
    global until
    if status == 401:
        if until <= time.monotonic():
            alert()
        until = time.monotonic() + 60
    gate = circuits[name]
    if generation != gate.generation:
        return
    gate.probing = False
    if status == 200:
        gate.failures = gate.until = 0
    elif status in (403, 404, 429, 502, 503, 504):
        gate.failures += 1
        if gate.until or gate.failures >= 5 or delay:
            gate.until = time.monotonic() + (delay or 60)
            gate.generation += 1
            gate.failures = 0
            alert()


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
        alert()


def alert():
    logging.error("Upstream circuit open")
    if hook:
        task = asyncio.create_task(notify())
        pending.add(task)
        task.add_done_callback(pending.discard)
