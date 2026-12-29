import os, tempfile, unittest, asyncio
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    DATA_DIR=tmp.name, ADMIN_KEY="test" * 8, MESSAGES_URL="",
    ALERT_URL="", ALLOW_SDK_IDS="0",
)
import pyotp, json, secrets, time
from pathlib import Path
from argon2 import PasswordHasher

seed = pyotp.random_base32()
os.environ.update(CONFIG_DIR=tmp.name, LOCAL_HTTP="1")
Path(tmp.name, "auth.json").write_text(
    json.dumps(dict(seed=seed, password=PasswordHasher().hash("admin-pass-test")))
)
import app

admin = {"X-MG": "1"}
body = dict(
    model="local-demo", messages=[{"role": "user", "content": "Hello"}], max_tokens=50
)


class Tests(unittest.TestCase):
    def setUp(self):
        app.sql("DELETE FROM keys")
        app.sql("DELETE FROM logs")
        app.busy.clear()
        app.sql("DELETE FROM otp")
        app.sql("DELETE FROM sessions")
        app.security.attempts.clear()
        app.monitor.circuits.clear()
        app.monitor.until = 0
        app.monitor.failures = 0
        app.unsettled.clear()
        # Pin the server's TOTP step and generate the corresponding exact code.
        # No wall-clock sleeps or bypassing the real password/OTP replay checks.
        self.step = app.security.otp_step()
        self.step_clock = patch.object(app.security, "otp_step", return_value=self.step)
        self.clock = self.step_clock.start()
        self.addCleanup(self.step_clock.stop)
        self.code = pyotp.TOTP(seed).generate_otp(self.step)
        self.c = TestClient(app.app)
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.c.headers.update(admin)
        self.assertEqual(
            self.c.post(
                "/admin/login",
                json=dict(password="admin-pass-test", code=self.code),
            ).status_code,
            200,
        )
        self.c.headers.update({"Idempotency-Key": secrets.token_hex(12)})

    def funded(self):
        k = self.member(90)
        self.uid = self.c.get("/v1/usage", headers=k).json()["id"]
        self.c.patch(f"/admin/keys/{self.uid}", json={"cap": 100})
        self.credit = dict(ref=secrets.token_hex(10), kind="充值", amount="10")
        self.assertEqual(
            self.c.post(f"/admin/keys/{self.uid}/funds", json=self.credit).status_code,
            200,
        )
        return k

    def member(self, i=0):
        r = self.c.post("/admin/keys", headers=admin, json=dict(name=str(i), cap=1))
        return {"Authorization": "Bearer " + r.json()["key"]}

    def test_access(self):
        self.assertEqual(self.c.get("/v1/usage").status_code, 401)
        key = self.member()
        self.assertEqual(self.c.get("/admin/keys", headers=key).status_code, 403)
        uid = self.c.get("/v1/usage", headers=key).json()["id"]
        self.c.delete("/admin/keys/" + str(uid), headers=admin)
        self.assertEqual(self.c.get("/v1/usage", headers=key).status_code, 401)

    def test_limit(self):
        for i in range(5):
            self.member(i)
        self.assertEqual(
            self.c.post(
                "/admin/keys", headers=admin, json=dict(name="6", cap=2)
            ).status_code,
            409,
        )

    def test_quota(self):
        k = self.member()
        for code in (200, 429):
            self.assertEqual(
                self.c.post(
                    "/v1/messages",
                    headers={**k, "Idempotency-Key": secrets.token_hex(12)},
                    json=body,
                ).status_code,
                code,
            )

    def test_live_concurrency(self):
        k = self.funded()

        async def run():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app.app), base_url="http://test"
            ) as c:
                replies = await asyncio.gather(
                    *(
                        c.post(
                            "/v1/messages",
                            headers={**k, "Idempotency-Key": secrets.token_hex(10)},
                            json=dict(body, stream=True),
                        )
                        for i in range(3)
                    )
                )
                self.assertEqual(
                    sorted(r.status_code for r in replies), [200, 200, 429]
                )
                for r in replies:
                    if r.status_code == 200:
                        self.assertIn("message_stop", r.text)
                self.assertEqual(app.busy[self.uid], 0)

        asyncio.run(run())

    def test_stream(self):
        async def send(req, stream):
            self.assertEqual(req.headers["x-api-key"], "upstream")
            self.assertNotIn("authorization", req.headers)
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=b'data: {"type":"message_start","message":{"usage":{"input_tokens":10}}}\n\ndata: {"type":"message_delta","usage":{"output_tokens":4}}\n\ndata: {"type":"message_stop"}\n\n',
            )

        with patch.multiple(
            app, url="https://example.org/v1/messages", secret="upstream"
        ), patch.object(app.app.state.client, "send", send):
            r = self.c.post(
                "/v1/messages", headers=self.funded(), json=dict(body, stream=True)
            )
            self.assertIn("message_stop", r.text)
            self.assertEqual(app.usage(self.uid)["tokens"], 14)

    def test_failure(self):
        async def send(req, stream):
            raise httpx.ConnectError("fail")

        with patch.object(app, "url", "https://example.org"), patch.object(
            app.app.state.client, "send", send
        ):
            self.assertEqual(
                self.c.post(
                    "/v1/messages", headers=self.funded(), json=dict(body, stream=True)
                ).status_code,
                502,
            )
            self.assertEqual(app.busy[self.uid], 0)

    def test_invalid_success_response_is_not_success(self):
        k = self.funded()
        for malformed in (
            httpx.Response(200, content=b"<html>maintenance</html>"),
            httpx.Response(200, json={"type": "error", "usage": {"input_tokens": 10, "output_tokens": 1}}),
            httpx.Response(200, json={"usage": {"input_tokens": 10}}),
            httpx.Response(200, json={"usage": {"input_tokens": -1, "output_tokens": 2}}),
        ):
            async def send(req, stream):
                return malformed
            nonce = secrets.token_hex(12)
            with patch.object(app, "url", "https://example.org"), patch.object(
                app.app.state.client, "send", send
            ):
                r = self.c.post("/v1/messages", headers={**k, "Idempotency-Key": nonce}, json=body)
            self.assertEqual(r.status_code, 502)
            row = app.sql("SELECT state,charged FROM ledger WHERE uid=? AND nonce=?", (self.uid,nonce))[0]
            self.assertEqual(row, {"state": "review", "charged": None})
            self.assertEqual(app.busy[self.uid], 0)

    def test_stream_early_eof_explicit_error(self):
        async def send(req, stream):
            return httpx.Response(200, headers={"Content-Type":"text/event-stream"}, content=
                b'data: {"type":"message_start","message":{"usage":{"input_tokens":5}}}\n\n'
                b'data: {"type":"content_block_delta","delta":{"text":"partial"}}\n\n')
        k = self.funded()
        with patch.object(app, "url", "https://example.org"), patch.object(app.app.state.client, "send", send):
            r = self.c.post("/v1/messages", headers=k, json=dict(body, stream=True))
        self.assertEqual(r.status_code, 200)  # headers were already sent
        self.assertIn("partial",r.text)
        self.assertIn('event: error', r.text)
        self.assertNotIn('"type":"message_stop"', r.text)
        row=app.sql("SELECT state,charged FROM ledger WHERE uid=?", (self.uid,))[0]
        self.assertEqual(row, {"state":"review","charged":None})
        self.assertEqual(app.busy[self.uid],0)

    def test_concurrent_duplicate_only_one_upstream(self):
        k = self.funded()
        calls = 0
        async def send(req, stream):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.1)
            return httpx.Response(200,json={"usage":{"input_tokens":100,"output_tokens":10}})
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url="http://test") as c:
                headers={**k,"Idempotency-Key":"duplicate-concurrent-001"}
                replies=await asyncio.gather(*(c.post("/v1/messages",headers=headers,json=body) for _ in range(2)))
                self.assertEqual(sorted(r.status_code for r in replies),[200,409])
        with patch.object(app,"url","https://example.org"),patch.object(app.app.state.client,"send",send):
            asyncio.run(run())
        self.assertEqual(calls,1)
        rows=app.sql("SELECT state,charged FROM ledger WHERE uid=?",(self.uid,))
        self.assertEqual(rows,[{"state":"done","charged":100*app.inrate+10*app.outrate}])
        self.assertEqual(len(self.c.get("/v1/funds",headers=k).json()),2)
        self.assertEqual(app.busy[self.uid],0)

    def test_invalid(self):
        self.assertEqual(
            self.c.post(
                "/v1/messages", headers=self.funded(), json=dict(body, max_tokens=-1)
            ).status_code,
            400,
        )

    def test_last_dollar(self):
        from concurrent.futures import ThreadPoolExecutor
        import time

        def compete(i):
            try:
                app.reserve(0, int(time.time()), app.daily // 2 + 1)
                return 200
            except app.HTTPException as exc:
                return exc.status_code

        with ThreadPoolExecutor(2) as ex:
            self.assertEqual(sorted(ex.map(compete, [1, 2])), [200, 429])

    def test_global(self):
        with patch.object(app, "pool", 1):
            self.assertEqual(
                self.c.post(
                    "/v1/messages", headers=self.member(), json=body
                ).status_code,
                429,
            )

    def test_incomplete(self):
        async def send(req, stream):
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=b'data: {"type":"message_start","message":{"usage":{"input_tokens":5,"output_tokens":1}}}\n\n',
            )

        with patch.object(app, "url", "https://example.org"), patch.object(
            app.app.state.client, "send", send
        ):
            self.c.post(
                "/v1/messages", headers=self.funded(), json=dict(body, stream=True)
            )
        item = self.c.get("/admin/review", headers=admin).json()[0]
        self.assertGreater(item["amount"], 0)
        path = "/admin/review/" + str(item["id"])
        for h, code in [(self.member(), 403), (admin, 200), (admin, 409)]:
            self.assertEqual(
                self.c.post(path, headers=h, json={"amount": "0.001"}).status_code, code
            )
        self.assertEqual(app.wallet(self.uid)["wallet"]["paid"], 0.001)
        self.assertEqual(app.wallet(self.uid)["wallet"]["hold"], 0)

    def test_bill(self):
        async def send(req, stream):
            return httpx.Response(
                200, json={"usage": {"input_tokens": 100, "output_tokens": 10}}
            )

        with patch.object(app, "url", "https://example.org"), patch.object(
            app.app.state.client, "send", send
        ):
            self.c.post("/v1/messages", headers=self.funded(), json=body)
        self.assertEqual(
            app.wallet(self.uid)["wallet"]["paid"],
            (100 * app.inrate + 10 * app.outrate) / app.USD,
        )

    def test_member_isolation(self):
        k = self.member()
        uid = self.c.get("/v1/usage", headers=k).json()["id"]
        for method, path in [
            ("GET", "summary"),
            ("GET", "review"),
            ("PATCH", f"keys/{uid}"),
            ("POST", f"keys/{uid}/rotate"),
            ("DELETE", f"keys/{uid}"),
        ]:
            self.assertEqual(
                self.c.request(
                    method, "/admin/" + path, headers=k, json={"active": False}
                ).status_code,
                403,
            )
        self.assertNotIn("pool", self.c.get("/v1/usage", headers=k).json()["wallet"])

    def test_rotate_pause(self):
        k = self.member()
        uid = self.c.get("/v1/usage", headers=k).json()["id"]
        path = "/admin/keys/" + str(uid)
        self.c.post(
            "/v1/messages",
            headers={**k, "Idempotency-Key": secrets.token_hex(12)},
            json=body,
        )
        self.c.patch(path, headers=admin, json={"active": False})
        self.assertEqual(self.c.get("/v1/usage", headers=k).status_code, 401)
        new = {"x-api-key": self.c.post(path + "/rotate", headers=admin).json()["key"]}
        self.c.patch(path, headers=admin, json={"active": True})
        self.assertEqual(self.c.get("/v1/usage", headers=k).status_code, 401)
        self.assertEqual(self.c.get("/v1/usage", headers=new).json()["calls"], 1)
        self.assertEqual(
            self.c.post(
                "/v1/messages",
                headers={**new, "Idempotency-Key": secrets.token_hex(12)},
                json=body,
            ).status_code,
            429,
        )

    def test_individual_limit(self):
        k = self.member()
        uid = self.c.get("/v1/usage", headers=k).json()["id"]
        path = "/admin/keys/" + str(uid)
        self.assertEqual(
            self.c.patch(
                path, headers=admin, json={"daily": 0.000001, "monthly": 1}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.c.post(
                "/v1/messages",
                headers={**k, "Idempotency-Key": secrets.token_hex(12)},
                json=body,
            ).status_code,
            429,
        )
        self.assertEqual(
            self.c.patch(path, headers=admin, json={"daily": 1}).status_code, 200
        )
        self.assertEqual(
            self.c.post(
                "/v1/messages",
                headers={**k, "Idempotency-Key": secrets.token_hex(12)},
                json=body,
            ).status_code,
            200,
        )

    def test_replay_otp_and_csrf(self):
        self.assertEqual(
            self.c.post(
                "/admin/login",
                json=dict(password="admin-pass-test", code=self.code),
            ).status_code,
            401,
        )
        self.assertEqual(
            self.c.get("/admin/summary", headers={"X-MG": "0"}).status_code, 403
        )
        self.assertEqual(self.c.post("/admin/logout").status_code, 200)
        self.assertEqual(self.c.get("/admin/summary").status_code, 401)

    def test_otp_boundary_during_password_hash(self):
        # Simulate exactly one boundary crossing while Argon2 checks password.
        # The request-arrival step is still accepted and recorded only once.
        self.clock.return_value = self.step + 1
        code = pyotp.TOTP(seed).generate_otp(self.step + 1)
        verify = app.security.ph.verify
        def cross(*args, **kwargs):
            result = verify(*args, **kwargs)
            self.clock.return_value = self.step + 2
            return result
        with patch.object(type(app.security.ph), "verify", side_effect=cross):
            self.assertEqual(self.c.post("/admin/login", json={"password":"admin-pass-test","code":code}).status_code,200)
        self.assertEqual(app.sql("SELECT step FROM otp ORDER BY step"), [{"step":self.step},{"step":self.step+1}])
        # Now the prior code is expired, and a request with the next code works.
        self.assertEqual(self.c.post("/admin/login", json={"password":"admin-pass-test","code":code}).status_code,401)
        next_code=pyotp.TOTP(seed).generate_otp(self.step+2)
        self.assertEqual(self.c.post("/admin/login", json={"password":"admin-pass-test","code":next_code}).status_code,200)
        self.assertEqual(self.c.post("/admin/login", json={"password":"admin-pass-test","code":next_code}).status_code,401)

    def test_web_and_api(self):
        info = self.c.post("/admin/keys", json=dict(name="Jay", cap=2)).json()
        self.assertEqual(
            self.c.post(
                "/auth/login", json=dict(name="Jay", password=info["key"])
            ).status_code,
            401,
        )
        res = self.c.post(
            "/auth/login", json=dict(name="Jay", password=info["password"])
        )
        self.assertIn("HttpOnly", res.headers["set-cookie"])
        self.assertEqual(self.c.get("/v1/usage").status_code, 200)
        self.c.post(
            "/auth/password",
            json=dict(old=info["password"], password="another-long-password"),
        )
        self.assertEqual(self.c.get("/v1/usage").status_code, 401)
        self.assertEqual(
            self.c.get("/v1/usage", headers={"x-api-key": info["key"]}).status_code, 200
        )

    def test_money(self):
        k = self.funded()
        path = f"/admin/keys/{self.uid}/funds"
        self.assertEqual(self.c.post(path, json=self.credit).status_code, 409)
        self.assertEqual(
            self.c.post(
                path, json=dict(kind="退款", amount="11", ref="refund-001")
            ).status_code,
            409,
        )
        self.assertEqual(self.c.delete(f"/admin/keys/{self.uid}").status_code, 409)
        self.assertEqual(
            self.c.post(
                path, json=dict(kind="退款", amount="10", ref="refund-001")
            ).status_code,
            200,
        )
        with patch.object(app, "url", "https://example.org"):
            self.assertEqual(
                self.c.post("/v1/messages", headers=k, json=body).status_code, 402
            )

    def test_dedup(self):
        k = self.funded()

        async def send(req, stream):
            return httpx.Response(
                200, json={"usage": {"input_tokens": 100, "output_tokens": 10}}
            )

        with patch.object(app, "url", "https://example.org"), patch.object(
            app.app.state.client, "send", send
        ):
            for code in (200, 409):
                self.assertEqual(
                    self.c.post("/v1/messages", headers=k, json=body).status_code, code
                )
        cash = self.c.get("/v1/usage", headers=k).json()["cash"]
        self.assertEqual(cash["frozen"], 0)
        self.assertEqual(len(self.c.get("/v1/funds", headers=k).json()), 2)
        self.assertLess(cash["balance"], 10)

    def test_rate(self):
        k = self.funded()
        app.sql("UPDATE keys SET cap=100 WHERE id=?", (self.uid,))
        for n in range(21):
            r = self.c.post(
                "/v1/messages",
                headers={**k, "Idempotency-Key": secrets.token_hex(12)},
                json=body,
            )
            self.assertEqual(r.status_code, 200 if n < 20 else 429)

    def test_snapshot(self):
        import backup, sqlite3
        from cryptography.fernet import Fernet, InvalidToken
        from contextlib import closing

        self.funded()
        Path(tmp.name, "backup.key").write_bytes(Fernet.generate_key())
        with tempfile.TemporaryDirectory() as out, patch.object(
            backup, "out", Path(out)
        ):
            file = backup.snapshot()
            restored = Path(out, "fresh")
            backup.restore(file, restored)
            with closing(sqlite3.connect(restored / "gateway.db")) as db:
                self.assertEqual(
                    db.execute("select count(*) from sessions").fetchone()[0], 0
                )
                self.assertEqual(
                    db.execute(
                        "select sum(amount) from funds where uid=?", (self.uid,)
                    ).fetchone()[0],
                    10000000,
                )
            with self.assertRaises(FileExistsError):
                backup.restore(file, restored)
            file.write_bytes(file.read_bytes()[:-5])
            with self.assertRaises(InvalidToken):
                backup.restore(file, Path(out, "bad"))

    def test_circuit(self):
        import monitor

        with patch.multiple(monitor, failures=0, until=0, hook=""):
            for i in range(5):
                monitor.record(502)
            with self.assertRaises(app.HTTPException):
                monitor.before()
            with patch.object(
                monitor.time, "monotonic", return_value=monitor.until + 1
            ):
                monitor.before()

    def test_racing_wallet(self):
        from concurrent.futures import ThreadPoolExecutor

        k = self.funded()
        uid = self.uid

        def reserve_once(i):
            try:
                app.reserve(
                    uid,
                    int(time.time()),
                    800000000,
                    app.digest(k["Authorization"][7:]),
                    str(i) * 10,
                )
                return 200
            except app.HTTPException as e:
                return e.status_code

        with patch.object(app, "url", "https://example.org"), ThreadPoolExecutor(
            2
        ) as pool:
            self.assertEqual(sorted(pool.map(reserve_once, [1, 2])), [200, 402])
        self.assertGreater(app.billing.snapshot(uid)["frozen"], 0)

    def test_compare(self):
        import reconcile, io, sqlite3, datetime
        from contextlib import closing

        self.funded()
        app.sql(
            "INSERT INTO ledger(uid,ts,request_id,charged,state) VALUES(?,unixepoch(),'matching',1000000,'done')",
            (self.uid,),
        )
        with closing(sqlite3.connect(app.dbfile)) as db:
            report = reconcile.compare(
                db,
                str(datetime.datetime.now(datetime.timezone.utc).date()),
                io.StringIO("request_id,cost_usd\nmatching,0.001\nextra,2.00\n"),
            )
            ids = [i["request_id"] for i in report["differences"]]
            self.assertIn("extra", ids)
            self.assertNotIn("matching", ids)
