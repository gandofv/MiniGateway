"""Run on the Docker host. No credentials or resolved Compose output in logs."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit


def check(config, live):
    services = config["services"]
    host = services["https"]["environment"]["DOMAIN"]
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if not re.fullmatch(rf"(?:{label}\.)+[a-z]{{2,63}}", host or ""):
        raise SystemExit("请设置有效的公网域名 DOMAIN")
    env = services["gateway"]["environment"]
    if live:
        required = "MESSAGES_URL MODEL MODEL_KEY INPUT_PRICE OUTPUT_PRICE CNY_PER_USD MARKUP"
        missing = [k for k in required.split() if not (env.get(k) or "").strip()]
        if missing:
            raise SystemExit("缺少 " + ", ".join(missing))
        dest = urlsplit(env["MESSAGES_URL"])
        if dest.scheme != "https" or not dest.hostname or dest.username or dest.hostname == host:
            raise SystemExit("请检查上游 HTTPS 地址")
    elif any(env.get(k) for k in ("MESSAGES_URL", "MODEL_KEY")):
        raise SystemExit("演示模式请清空上游地址和密钥")
    return host


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def verify(host, paid):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    headers = {"X-MG": "1"}

    def request(path, payload=None):
        body = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request("https://" + host + path, body, headers)
        with opener.open(req, timeout=90 if body else 5) as response:
            return json.load(response)

    for _ in range(12):
        try:
            if request("/health").get("ok"):
                break
        except (OSError, ValueError):
            pass
        time.sleep(3)
    else:
        raise SystemExit("HTTPS 健康检查未通过，请检查 DNS、证书和容器状态")
    print("HTTPS 健康检查通过")
    if not paid:
        return
    key = getpass.getpass("本站成员密钥（非上游密钥）: ").strip()
    if not key.startswith("mg-"):
        raise SystemExit("请使用成员密钥")
    headers["Authorization"] = "Bearer " + key
    models = request("/v1/models")
    if models["demo"]:
        raise SystemExit("网关处于演示模式")
    model = models["first_id"]
    if input(f"向 {host} 发送一次可能计费的 {model} 请求，输入 YES 继续: ") != "YES":
        return
    nonce = secrets.token_hex(16)
    print("请求编号", nonce, "。若中断，请先查询此编号，不要直接重发。")
    headers.update({"Idempotency-Key": nonce, "Content-Type": "application/json"})
    reply = request("/v1/messages", dict(model=model, max_tokens=16,
                    messages=[dict(role="user", content="Reply with OK.")]))
    rows = request("/v1/receipts?nonce=" + nonce)
    if (not reply.get("content") or not rows or rows[0]["state"] != "done"
            or rows[0]["amount"] <= 0 or rows[0]["model"] != model):
        raise SystemExit("响应或结算异常，请检查请求明细")
    print("模型响应与扣费已确认，金额 ¥", rows[0]["amount"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["check", "init", "start", "verify"])
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--paid-probe", action="store_true")
    args = parser.parse_args()
    if args.paid_probe and not (args.live and args.step == "verify"):
        parser.error("--paid-probe 仅可与 verify --live 一起使用")
    os.chdir(Path(__file__).resolve().parent)
    env = Path(".env")
    if not env.is_file() or env.stat().st_mode & 0o077:
        raise SystemExit("请创建 .env 并执行 chmod 600 .env")
    cmd = ["docker", "compose"]
    config = subprocess.check_output(cmd + ["config", "--format", "json"], stderr=subprocess.PIPE)
    host = check(json.loads(config), args.live)
    print("配置预检通过", host, "真实模式" if args.live else "演示模式")
    if args.step == "init":
        subprocess.run(cmd + ["build"], check=True)
        subprocess.run(cmd + ["run", "--rm", "setup"], check=True)
    elif args.step == "start":
        subprocess.run(cmd + ["up", "-d", "--build", "--wait", "--wait-timeout", "120"], check=True)
        verify(host, False)
    elif args.step == "verify":
        verify(host, args.paid_probe)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit("部署或验证失败：" + type(exc).__name__ + "，请检查本机配置与服务状态") from None
