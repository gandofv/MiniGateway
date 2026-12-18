const $ = (s) => document.querySelector(s),
  by = (id) => $("#" + id),
  dialog = $("dialog"),
  box = by("content"),
  input = by("prompt"),
  section = $("section"),
  thread = by("thread");
const paths = {
  brand: "M2 18V9L12 3L22 9V18M6 20V11L12 7L18 11V20M10 21V14L12 12L14 14V21",
  plus: "M12 4V20M4 12H20",
  chart: "M4 3V21H21M9 16V10M14 16V5M19 16V8",
  key: "M15 14A6 6 0 1 0 10 9L3 16V21H8V18H11ZM16 7h.1",
  code: "M7 6L1 12L7 18M17 6L23 12L17 18M14 4L10 20",
  exit: "M10 4H4V20H10M10 12H22M17 7L22 12L17 17",
  panel: "M3 4H21V20H3ZM9 4V20",
  up: "M12 21V3M4 11L12 3L20 11",
  pen: "M4 20L9 19L21 7L17 3L5 15ZM14 6L18 10",
  book: "M12 6Q7 3 2 5V19Q7 17 12 20Q17 17 22 19V5Q17 3 12 6V20",
  idea: "M9 18H15M10 22H14M9 15C-4 0 28 0 15 15",
};
const icon = (k) =>
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' +
  paths[k] +
  '"/></svg>';
document
  .querySelectorAll("i")
  .forEach((e) => (e.outerHTML = icon(e.dataset.i)));
for (let j = 0; j < 3; j++)
  for (let i = 0; i < 14; i++) {
    let y = 49 + j * 12 + i * 2.5;
    by("land").innerHTML +=
      '<path d="M0 ' +
      y +
      " Q55 " +
      (y - 32 + j * 18) +
      " 110 " +
      (y + 5 - j * 6) +
      " T220 " +
      (y - 7) +
      ' V130H0" fill="#faf9f5" stroke="' +
      ["#cf8668", "#9a7058", "#725544"][j] +
      '" stroke-width=".9"/>';
  }
let me,
  controller,
  chats = [],
  chat = [],
  timer;
const mobile = () => innerWidth <= 760;
function fold() {
  if (mobile()) document.body.classList.add("fold");
}
fold();
by("menu").onclick = () => document.body.classList.toggle("fold");
by("shade").onclick = fold;
function pop(title, html, lock = false) {
  fold();
  $("h2").textContent = title;
  box.innerHTML = html;
  by("err").textContent = "";
  by("close").hidden = lock;
  dialog.oncancel = (e) => {
    if (lock) e.preventDefault();
  };
  dialog.showModal();
}
by("close").onclick = () => dialog.close();
function warn(e) {
  if (dialog.open) {
    by("err").textContent = e.message;
    return;
  }
  let t = by("toast");
  t.hidden = false;
  t.textContent = e.message;
  clearTimeout(timer);
  timer = setTimeout(() => (t.hidden = true), 3500);
}
async function call(path, method = "GET", body, signal) {
  let r = await fetch(path, {
    method,
    signal,
    headers: {
      "X-MG": "1",
      ...(method === "POST" ? { "Idempotency-Key": crypto.randomUUID() } : {}),
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw Error((await r.json()).detail || "请求失败");
  return signal ? r : r.json();
}
async function refresh() {
  me = await call("/v1/usage");
  by("model").textContent = me.model + " ⌄";
  by("remaining").textContent = "余额 ¥" + me.cash.spendable;
  by("name").textContent = me.name;
  by("avatar").textContent = me.name[0];
  by("role").textContent = "成员";

  by("state").textContent = me.demo ? "本地演示" : "已配置上游";
}
function login() {
  pop(
    "成员登录",
    '<p>使用管理员分配的名称和网页密码登录。</p><form><input required placeholder="成员名称" autocomplete=username><input type=password required placeholder="网页密码" autocomplete=current-password><button class="primary">进入工作区</button></form>',
    true,
  );
  $("form").onsubmit = async (e) => {
    e.preventDefault();
    let f = e.target.elements;
    try {
      await call("/auth/login", "POST", {
        name: f[0].value,
        password: f[1].value,
      });
      await refresh();
      dialog.close();
      box.replaceChildren();
      input.focus();
    } catch (e) {
      warn(e);
    }
  };
}
refresh().catch(login);
by("logout").onclick = async () => {
  try {
    await call("/auth/logout", "POST");
    location.reload();
  } catch (e) {
    warn(e);
  }
};
by("funds").onclick = async () => {
  try {
    await refresh();
    let list = await call("/v1/funds");
    pop(
      "人民币钱包",
      "<p>可用余额</p><h1>¥" +
        me.cash.spendable +
        "</h1><p>总余额 ¥" +
        me.cash.balance +
        "　冻结 ¥" +
        me.cash.frozen +
        '</p><button id="pw" class="outline">修改网页密码</button><p>最近流水</p>',
    );
    by("pw").onclick = () => {
      pop(
        "修改密码",
        '<form><input type=password required placeholder="原密码" autocomplete=current-password><input type=password minlength=12 required placeholder="新密码，至少 12 位" autocomplete=new-password><button class="primary">保存并重新登录</button></form>',
      );
      $("form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          let f = e.target.elements;
          await call("/auth/password", "POST", {
            old: f[0].value,
            password: f[1].value,
          });
          location.reload();
        } catch (e) {
          warn(e);
        }
      };
    };
    for (let r of list) {
      let p = document.createElement("div");
      p.className = "stat";
      p.textContent =
        new Date(r.ts * 1000).toLocaleString() +
        " · " +
        r.kind +
        " ¥" +
        r.amount +
        " · " +
        r.ref;
      box.append(p);
    }
    if (!list.length)
      box.insertAdjacentHTML("beforeend", '<p class="muted">暂无流水</p>');
  } catch (e) {
    warn(e);
  }
};
const money = (n) =>
  "$" +
  Number(n.toFixed(6)).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  });
function bar(label, spent, limit) {
  let p = Math.min(100, (100 * spent) / limit);
  return (
    '<div style="margin:17px 0"><div class="row">' +
    label +
    '<span class="push">' +
    money(spent) +
    " / " +
    money(limit) +
    '</span></div><div style="background:#eeeae1;border-radius:6px;margin-top:7px"><div style="width:' +
    p +
    "%;height:6px;border-radius:6px;background:" +
    (p >= 80 ? "#b64823" : "#808b68") +
    '"></div></div></div>'
  );
}
by("usage").onclick = async () => {
  try {
    await refresh();
    let w = me.wallet;
    pop(
      "用量与预算",

      bar("个人本月占用", w.paid + w.hold, w.monthly) +
        bar("个人今日占用", w.today, w.daily) +
        [
          ["可用成本预算", money(w.available)],
          ["本月已结算", money(w.paid)],
          ["本月预扣中", money(w.hold)],
          ["今日请求", me.calls + " / " + me.cap],
          ["今日 Token", me.tokens],
          ["失败或中断", me.errors],
        ]
          .map(
            ([k, v]) =>
              '<div class="stat row" style="padding:7px 0">' +
              k +
              '<strong class="push">' +
              v +
              "</strong></div>",
          )
          .join("") +
        '<p class="muted">占用包括预扣和已结算费用，按 UTC 自然日和自然月统计。' +
        (me.demo
          ? "演示回复不收费。"
          : "每百万 Token 售价（元） · 输入 " +
            me.prices.input_tokens +
            "，输出 " +
            me.prices.output_tokens +
            "，缓存读 " +
            me.prices.cache_read_input_tokens +
            "，缓存写 " +
            me.prices.cache_creation_input_tokens) +
        "</p>",
    );
  } catch (e) {
    warn(e);
  }
};
by("model").onclick = by("api").onclick = () => {
  pop(
    "API 接入",
    '<p>请使用独立 API 密钥。每次新请求用新编号，同一请求重试沿用原编号。</p><pre style="white-space:pre-wrap;overflow-wrap:anywhere"></pre><button class="outline">复制示例</button>',
  );
  $("pre").textContent =
    "REQUEST_ID=$(uuidgen)\ncurl " +
    location.origin +
    '/v1/messages \\\n  -H "Authorization: Bearer $MG_KEY" \\\n  -H "Idempotency-Key: $REQUEST_ID" -H "Content-Type: application/json" \\\n  -d ' +
    "'" +
    JSON.stringify({
      model: me.model,
      max_tokens: 512,
      stream: true,
      messages: [{ role: "user", content: "你好" }],
    }) +
    "'";
  $("#content button").onclick = () => copy($("pre").textContent);
};
async function copy(t) {
  try {
    await navigator.clipboard.writeText(t);
    by("err").textContent = "已复制";
  } catch {
    warn(Error("请手动选中复制"));
  }
}
document.querySelectorAll("#tips button").forEach(
  (b, i) =>
    (b.onclick = () => {
      input.value = [
        "请审查下面的代码，指出潜在问题并给出改进建议。\n",
        "请把下面这段文字润色得自然、简洁。\n",
        "请用一个具体的例子解释这个概念。\n",
        "请围绕以下主题提出五个不同的想法。\n",
      ][i];
      input.focus();
    }),
);
function render() {
  thread.replaceChildren();
  section.classList.toggle("chat", !!chat.length);
  for (let m of chat) {
    let a = document.createElement("article");
    a.className = m.role;
    a.textContent = m.content;
    thread.append(a);
  }
  thread.scrollTop = thread.scrollHeight;
  by("history").replaceChildren();
  for (let c of chats) {
    let b = document.createElement("button");
    b.textContent = c[0].content.slice(0, 38);
    b.classList.toggle("active", c === chat);
    b.onclick = () => openChat(c);
    by("history").append(b);
  }
}
function openChat(c) {
  if (controller) return warn(Error("请先停止生成"));
  fold();
  chat = c;
  input.value = "";
  render();
  input.focus();
}
by("new").onclick = () => openChat([]);
input.onkeydown = (e) => {
  if (!e.isComposing && e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (!controller) send();
  }
};
by("send").onclick = () => (controller ? controller.abort() : send());
async function send() {
  let text = input.value.trim();
  if (!text || !me) return;
  if (!chat.length) chats.unshift(chat);
  chat.push({ role: "user", content: text });
  input.value = "";
  render();
  controller = new AbortController();
  by("send").textContent = "■";
  by("send").title = "停止";
  let a = document.createElement("article");
  thread.append(a);
  a.textContent = "正在生成…";
  let result = "";
  try {
    let r = await call(
      "/v1/messages",
      "POST",
      { model: me.model, max_tokens: 2048, stream: true, messages: chat },
      controller.signal,
    );
    let buf = "",
      done = false;
    for await (let chunk of r.body.pipeThrough(new TextDecoderStream())) {
      let lines = (buf + chunk).split("\n");
      buf = lines.pop();
      for (let line of lines)
        if (line.startsWith("data:")) {
          let event = JSON.parse(line.slice(5));
          if (event.type === "error") throw Error("上游流中断");
          if (event.type === "message_stop") done = true;
          if (event.delta?.text) {
            result += event.delta.text;
            a.textContent = result;
            thread.scrollTop = thread.scrollHeight;
          }
        }
    }
    if (!done || !result) throw Error("未收到完整文本");
  } catch (e) {
    warn(e.name === "AbortError" ? Error("已停止生成") : e);
  } finally {
    if (result) chat.push({ role: "assistant", content: result });
    else {
      input.value = chat.pop().content;
      if (!chat.length) chats.shift();
    }
    controller = null;
    by("send").innerHTML = icon("up");
    by("send").title = "发送";
    render();
    refresh().catch(warn);
  }
}
