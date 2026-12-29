"""Optional real-browser smoke, isolated local data. Requires Playwright/Chromium."""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pyotp
from argon2 import PasswordHasher
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:18000"
PASSWORD = "fixture-admin-only"

with tempfile.TemporaryDirectory() as tmp:
    seed = pyotp.random_base32()
    Path(tmp, "auth.json").write_text(
        json.dumps(dict(seed=seed, password=PasswordHasher().hash(PASSWORD)))
    )
    env = dict(os.environ, DATA_DIR=tmp, CONFIG_DIR=tmp, LOCAL_HTTP="1",
               MESSAGES_URL="", MODEL_KEY="", ALERT_URL="", ALLOW_SDK_IDS="0")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
         "--port", "18000", "--no-access-log"], cwd=ROOT, env=env,
    )
    try:
        for i in range(100):
            if server.poll() is not None:
                raise RuntimeError("Cannot start isolated gateway")
            try:
                urllib.request.urlopen(BASE + "/health", timeout=.2).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("Gateway unavailable")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROME") or None,
                                         args=["--no-sandbox"])
            page = browser.new_page(viewport={"width":1440,"height":1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/admin")
            page.get_by_placeholder("管理员密码").fill(PASSWORD)
            if time.time() % 30 > 26:
                time.sleep(5)
            page.get_by_placeholder("动态验证码").fill(pyotp.TOTP(seed).now())
            page.get_by_role("button", name="进入管理后台").click()
            page.locator("main").wait_for(state="visible",timeout=12000)
            assert page.locator("#status").inner_text() == "本地演示"
            assert not page.locator("#insights").is_visible()
            page.locator("#more-actions summary").click()
            page.locator("#audit").click()
            page.get_by_role("heading",name="最近操作").wait_for()
            page.locator("#close").click()
            assert not page.locator("#insights").is_visible()
            page.locator("#review").click()
            page.get_by_text("没有待核算的请求。").wait_for()
            page.locator("#close").click()
            page.locator("#add").click()
            page.get_by_placeholder("成员名称").fill("Demo member")
            page.get_by_role("button",name="创建并生成密钥").click()
            page.get_by_role("heading",name="凭据仅显示一次").wait_for()
            page.locator("#close").click()
            page.get_by_text("Demo member",exact=True).wait_for()
            page.locator("tbody button").click()
            page.get_by_role("button",name="钱包与流水").click()
            page.get_by_role("heading", name="人民币钱包 · #1").wait_for()
            page.locator("#close").click()
            # Profit analysis remains available but de-emphasized.
            page.locator("#more-actions summary").click()
            page.locator("#insights").click()
            page.locator("dialog[open]").wait_for()
            page.keyboard.press("Escape")
            page.locator("dialog[open]").wait_for(state="hidden")
            if os.getenv("SCREEN_FILE"):
                page.screenshot(path=os.environ["SCREEN_FILE"],full_page=True,animations="disabled")
            for width in (390, 320):
                page.set_viewport_size({"width":width,"height":860})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator("#more-actions summary").click()
                assert page.locator("#audit").is_visible()
                page.locator("#more-actions summary").click()
            assert not errors, errors
            browser.close()
            print("Admin browser smoke passed: login, overview, audit, review, member, wallet, insights, responsive menu.")
    finally:
        server.terminate()
        server.wait(timeout=10)
