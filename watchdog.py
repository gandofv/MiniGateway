"""Optional host cron job. Never starts deliberately stopped containers."""

import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".watchdog"
HEALTH = """import urllib.request, json
with urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=4) as r:
    if json.load(r).get('ok') is not True: raise SystemExit(1)
"""
STORAGE = """import shutil
d=shutil.disk_usage('/srv/data')
print(int(100*d.used/d.total))
"""
BACKUP = """import pathlib,time
ts=max((p.stat().st_mtime for p in pathlib.Path('/srv/backups').glob('mg-*.enc')),default=0)
print(int(time.time()-ts))
"""
NOTIFY = """import os,sys,json,urllib.request
url=os.getenv('ALERT_URL','')
if url.startswith('https://'):
    req=urllib.request.Request(url,json.dumps(dict(service='MiniGateway',event=sys.argv[1])).encode(),{'Content-Type':'application/json'})
    urllib.request.urlopen(req,timeout=5).close()
"""


def compose(*args, timeout=12):
    result = subprocess.run(
        ["docker", "compose", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )
    return result.stdout.strip()


def run(service, code, *args):
    return compose("exec", "-T", service, "python", "-c", code, *args)


def scan(state, now):
    running = compose("ps", "--status", "running", "--services").splitlines()
    if "gateway" not in running:
        state["failures"] = 0
        print("Gateway is not running. Automatic start skipped.", flush=True)
        return

    def alert(event):
        print(event, flush=True)
        if now - state.get(event, 0) < 900:
            return
        try:
            run("gateway", NOTIFY, event)
            state[event] = now
        except subprocess.SubprocessError:
            print("Webhook delivery failed", flush=True)

    try:
        run("gateway", HEALTH)
        state["failures"] = 0
    except subprocess.SubprocessError:
        state["failures"] = state.get("failures", 0) + 1
    try:
        if int(run("gateway", STORAGE)) >= 80:
            alert("disk_high")
        if "snapshots" not in running or int(run("snapshots", BACKUP)) > 7200:
            alert("snapshot_stale")
    except (subprocess.SubprocessError, ValueError):
        alert("storage_check_failed")
    if state["failures"] >= 3:
        # Docker must independently agree that the running process is unhealthy.
        if (
            "gateway"
            not in compose("ps", "--status", "running", "--services").splitlines()
        ):
            return
        cid = compose("ps", "-q", "gateway")
        if not cid:
            return
        health = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", cid],
            text=True,
            timeout=8,
        ).strip()
        if health != "unhealthy":
            alert("health_check_failed")
            return
        if now - state.get("restart", 0) < 1800:
            alert("restart_throttled")
            return
        alert("restarting_unhealthy_gateway")
        state.update(restart=now, failures=0)
        save(state)
        compose("restart", "-t", "20", "gateway", timeout=60)


def save(state):
    tmp = STATE / "state.tmp"
    tmp.write_text(json.dumps(state))
    os.replace(tmp, STATE / "state.json")


def main():
    os.umask(0o077)
    STATE.mkdir(exist_ok=True)
    with (STATE / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        file = STATE / "state.json"
        state = json.loads(file.read_text()) if file.exists() else {}
        now = int(time.time())
        if now - state.get("last", 0) > 150:
            state["failures"] = 0
        state["last"] = now
        scan(state, now)
        save(state)


if __name__ == "__main__":
    main()
