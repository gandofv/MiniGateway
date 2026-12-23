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
  $("dialog h2").textContent = title;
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
  if (e.name === "TimeoutError") e = Error("查询超时，请检查网络后重新查询");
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
async function call(path, method = "GET", body, signal, nonce) {
  let r = await fetch(path, {
    method,
    signal:
      signal ?? (method === "GET" ? AbortSignal.timeout?.(15000) : undefined),
    headers: {
      "X-MG": "1",
      ...(me?.id && path.startsWith("/v1/")
        ? { "X-Member": String(me.id) }
        : {}),
      ...(method === "POST"
        ? { "Idempotency-Key": nonce || crypto.randomUUID() }
        : {}),
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!r.ok) {
    if (r.status === 401 && me && path.startsWith("/v1/"))
      throw Error("登录已过期，请保存当前内容后刷新登录");
    const info = await r.json().catch(() => ({}));
    throw Error(info.detail || "请求未完成，请检查网络或稍后重试");
  }
  return signal ? r : r.json();
}
let usageRevision = 0;
async function refresh() {
  const revision = ++usageRevision;
  const updated = await call("/v1/usage");
  if (revision !== usageRevision) return;
  me = updated;
  restore();
  updateTitle();
  by("remaining").textContent = "余额 ¥" + me.cash.spendable;
  by("name").textContent = me.name;
  by("avatar").textContent = me.name[0];
  by("role").textContent = "成员";

  by("state").textContent = me.demo ? "本地演示" : "服务状态";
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
          : "默认模型每百万 Token 售价（元） · 输入 " +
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
by("api").onclick = () => {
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
      model: picked(),
      max_tokens: 512,
      stream: true,
      messages: [{ role: "user", content: "你好" }],
    }) +
    "'";
  $("#content button").onclick = () => copy($("pre").textContent);
};
async function copy(t, button) {
  try {
    await navigator.clipboard.writeText(t);
    if (button) {
      let old = button.textContent;
      button.textContent = "已复制";
      setTimeout(() => (button.textContent = old), 1400);
    } else by("err").textContent = "已复制";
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
function action(label, run, style = "") {
  const b = document.createElement("button");
  b.textContent = label;
  b.className = style;
  b.onclick = run;
  return b;
}
function element(tag, cls, text = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}
const yuan = (n) =>
  "¥" +
  Number(n.toFixed(6)).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  });
const delay = (n) =>
  n == null ? "—" : n < 1000 ? n + " ms" : (n / 1000).toFixed(2) + " 秒";
const stateText = {
  done: "已结算",
  manual: "已核算",
  released: "已解冻 · 未扣费",
  review: "待核算",
  open: "处理中",
};
function receiptText(r) {
  let c = r.counts,
    waiting = ["open", "review"].includes(r.state);
  return [
    r.model,
    c.input_tokens != null ? "输入 " + c.input_tokens : null,
    c.output_tokens != null ? "输出 " + c.output_tokens : null,
    r.first_ms != null ? "首字 " + delay(r.first_ms) : null,
    r.state === "released"
      ? stateText.released
      : waiting
        ? stateText[r.state] + " · 冻结 " + yuan(r.held)
        : yuan(r.amount),
  ]
    .filter(Boolean)
    .join("  ·  ");
}
function detail(r) {
  pop("请求详情", '<div id="rows"></div>');
  const c = r.counts;
  for (const [k, v] of [
    ["状态", stateText[r.state]],
    ["发送时间", new Date(r.ts * 1000).toLocaleString()],
    ["模型", r.model],
    [
      "输入 / 输出 Token",
      (c.input_tokens ?? "—") + " / " + (c.output_tokens ?? "—"),
    ],
    [
      "缓存读取 / 写入",
      (c.cache_read_input_tokens ?? 0) +
        " / " +
        (c.cache_creation_input_tokens ?? 0),
    ],
    ["首字 / 总耗时", delay(r.first_ms) + " / " + delay(r.total_ms)],
    ["冻结金额", yuan(r.held)],
    [
      "实际扣款",
      r.state === "review" || r.state === "open" ? "待确认" : yuan(r.amount),
    ],
    ["请求编号", r.nonce || "#" + r.id],
  ]) {
    let row = element("div", "row stat", k);
    row.append(element("strong", "push", v));
    by("rows").append(row);
  }
  box.append(action("返回请求列表", showBills, "outline"));
}
async function showBills() {
  try {
    const rows = await call("/v1/receipts");
    pop(
      "请求明细",
      '<p class="muted">最近 50 次请求 · 仅显示本账号，金额单位为人民币</p>',
    );
    if (!rows.length)
      box.append(element("p", "", "发送第一条消息后，可在这里核对用量。"));
    for (let r of rows) {
      let row = action("", () => detail(r), "choice");
      row.append(
        element(
          "b",
          "",
          new Date(r.ts * 1000).toLocaleString() + " · " + stateText[r.state],
        ),
        element("small", "", receiptText(r)),
      );
      box.append(row);
    }
  } catch (e) {
    warn(e);
  }
}
by("bills").onclick = showBills;
let selected,
  profile,
  remember = false,
  storageKey;
function picked() {
  return selected || me.model;
}
function updateTitle() {
  by("model").textContent = picked() + "  ⌄";
  by("model").title = picked();
}
async function choose() {
  if (controller) return;
  try {
    let list = await call("/v1/models");
    pop(
      "选择模型",
      '<p class="muted">每百万 Token 售价（人民币） · 切换后会携带当前对话上下文。</p>',
    );
    if (list.paused)
      box.append(
        element("p", "bad", "服务暂时暂停，约 " + list.paused + " 秒后再试。"),
      );
    for (let m of list.data) {
      let b = action(
        "",
        () => {
          selected = m.id;
          updateTitle();
          dialog.close();
          input.focus();
        },
        "choice" + (picked() === m.id ? " chosen" : ""),
      );
      b.append(element("b", "", m.id + (picked() === m.id ? "   ✓" : "")));
      const p = m.prices;
      b.append(
        element(
          "div",
          "",
          list.demo
            ? m.id === "code-demo"
              ? "代码排版示例 · 免费"
              : "基础对话示例 · 免费"
            : "输入 " +
                yuan(p.input_tokens) +
                "   /   输出 " +
                yuan(p.output_tokens),
        ),
      );
      if (!list.demo)
        b.append(
          element(
            "small",
            "",
            "缓存读 " +
              yuan(p.cache_read_input_tokens) +
              " · 缓存写 " +
              yuan(p.cache_creation_input_tokens),
          ),
        );
      b.append(
        element(
          "small",
          "",
          m.samples
            ? "近 24 小时 · 完成 " +
                m.completed +
                "/" +
                m.samples +
                " · 平均首字 " +
                delay(m.first_ms)
            : "近 24 小时 · 暂无样本",
        ),
      );
      if (m.paused) {
        b.append(
          element("small", "bad", "暂时不可用 · 约 " + m.paused + " 秒后再试"),
        );
        b.disabled = true;
      }
      box.append(b);
    }
  } catch (e) {
    warn(e);
  }
}
by("model").onclick = choose;
by("state").onclick = async () => {
  try {
    let list = await call("/v1/models");
    pop(
      "服务状态",
      '<p class="muted">近 7 天实际请求 · UTC 日期 · 已排除用户主动断开。数字为完成数 / 总数，空白日期不计入成功率。</p>',
    );
    box.append(
      element(
        "p",
        list.paused ? "bad" : "",
        list.paused
          ? "上游暂时暂停，约 " + list.paused + " 秒后可重试"
          : list.demo
            ? "本地演示 · 以下仅为演示请求"
            : "网关可访问 · 以下为历史观测",
      ),
    );
    for (const m of list.data) {
      let card = element("div", "stat");
      card.append(
        element("strong", "", m.id),
        element("p", "muted", "近 24 小时平均首字 " + delay(m.first_ms)),
      );
      if (m.paused)
        card.append(
          element("small", "bad", "暂停中 · 约 " + m.paused + " 秒后再试"),
        );
      let week = element("div", "week");
      for (let d = list.day - 6; d <= list.day; d++) {
        let day = m.days.find((x) => x.day === d),
          col = element("div", "");
        col.append(
          element(
            "small",
            "",
            new Date(d * 86400000).toISOString().slice(5, 10).replace("-", "/"),
          ),
          element(
            "div",
            !day
              ? "stripe"
              : day.samples === day.completed
                ? "stripe ok"
                : "stripe warn",
          ),
          element("small", "", day ? day.completed + "/" + day.samples : "—"),
        );
        week.append(col);
      }
      card.append(week);
      box.append(card);
    }
    box.append(action("选择模型", choose, "outline"));
  } catch (e) {
    warn(e);
  }
};
const theme = by("theme");
function dark(on) {
  document.body.dataset.mgTheme = on ? "dark" : "light";
  theme.textContent = on ? "☀" : "☾";
  theme.title = on ? "切换浅色" : "切换深色";
}
try {
  dark(localStorage.getItem("mg:theme") === "dark");
} catch {
  dark(false);
}
theme.onclick = () => {
  dark(document.body.dataset.mgTheme !== "dark");
  try {
    localStorage.setItem("mg:theme", document.body.dataset.mgTheme);
  } catch {}
};

function restore() {
  if (profile === me.id) return;
  profile = me.id;
  storageKey = "mg:chat:v2:" + profile;
  chats = [];
  chat = [];
  selected = me.model;
  remember = false;
  try {
    let saved = localStorage.getItem(storageKey);
    if (saved) {
      chats = JSON.parse(saved).filter(
        (c) => Array.isArray(c) && c[0]?.role === "user",
      );
      remember = true;
    }
  } catch {
    warn(Error("本地记录不可用，已切换至仅本页"));
  }
  render();
}
function save() {
  if (!remember) return;
  try {
    localStorage.setItem(storageKey, JSON.stringify(chats));
  } catch {
    warn(Error("未能保存，请先导出重要对话或清理本地空间。"));
  }
}
by("store").onclick = () => {
  if (remember) {
    if (!confirm("关闭并清除此账号在本机保存的对话？当前页面仍保留会话。"))
      return;
    try {
      localStorage.removeItem(storageKey);
    } catch {
      return warn(Error("无法清除浏览器存储"));
    }
    remember = false;
  } else {
    if (
      !confirm(
        "对话会以明文保存在本浏览器，退出账号后仍保留。请仅在个人设备上启用。",
      )
    )
      return;
    remember = true;
    save();
  }
  sidebar();
};
function sidebar() {
  by("store").textContent = remember ? "本机保存 ✓" : "仅本页 ⌄";
  by("history").replaceChildren();
  let q = by("find").value.toLowerCase().trim();
  for (let c of chats) {
    if (q && !c.some((m) => m.content.toLowerCase().includes(q))) continue;
    let b = action(
      c[0].content.slice(0, 48),
      () => openChat(c),
      c === chat ? "active" : "",
    );
    by("history").append(b);
  }
  if (!by("history").childElementCount)
    by("history").append(
      element(
        "p",
        "muted empty",
        q ? "未找到匹配的对话" : "新对话会出现在这里",
      ),
    );
}
by("find").oninput = sidebar;
by("more").onclick = () => {
  if (controller) return;
  pop("对话选项", "");
  box.append(
    action(
      "导出 Markdown",
      () => {
        let file = new Blob(
          [
            chat
              .map(
                (m) =>
                  "## " +
                  (m.role === "user" ? "我" : m.model || "助手") +
                  "\n\n" +
                  m.content,
              )
              .join("\n\n"),
          ],
          { type: "text/markdown;charset=utf-8" },
        );
        let a = document.createElement("a");
        a.href = URL.createObjectURL(file);
        a.download = "MiniGateway-" + Date.now() + ".md";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 3000);
        dialog.close();
      },
      "choice",
    ),
    action(
      "删除这段对话",
      () => {
        if (confirm("删除当前对话？已产生的账单会保留。")) {
          chats = chats.filter((c) => c !== chat);
          save();
          dialog.close();
          openChat([]);
        }
      },
      "choice bad",
    ),
  );
};
function render() {
  thread.replaceChildren();
  section.classList.toggle("chat", !!chat.length);
  by("title").textContent = chat[0]?.content.slice(0, 42) || "对话";
  by("more").hidden = !chat.length;
  by("notice").hidden = true;
  for (const [idx, m] of chat.entries()) thread.append(article(m, idx));
  thread.scrollTop = thread.scrollHeight;
  sidebar();
}
function article(m, idx) {
  let a = element("article", m.role);
  if (m.role === "user") {
    a.textContent = m.content;
  } else {
    let answer = element("div", "answer");
    window.renderAnswer(answer, m.content, copy);
    a.append(answer);
    let tools = element("div", "actions row");
    if (m.receipt)
      tools.append(
        action(receiptText(m.receipt), () => detail(m.receipt), "receipt"),
      );
    else if (m.nonce)
      tools.append(action("查看扣费状态", () => lookup(m, true), "receipt"));
    if (m.content)
      tools.append(action("复制", (e) => copy(m.content, e.currentTarget)));
    if (m.issue) a.append(element("div", "bad", m.issue));
    if (m.nonce && (!m.receipt || ["open", "review"].includes(m.receipt.state)))
      tools.append(action("刷新状态", () => lookup(m, true)));
    if (idx === chat.length - 1) {
      if (!m.receipt && m.issue)
        tools.append(action("原编号重试", () => retry(m)));
      tools.append(
        action("编辑提问", () => branch(false)),
        action("重新生成", () => branch(true)),
      );
    }
    a.append(tools);
  }
  return a;
}
function updateMessage(m) {
  const idx = chat.indexOf(m);
  if (idx < 0 || !thread.children[idx]) return;
  const follow =
    thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90;
  thread.children[idx].replaceWith(article(m, idx));
  if (follow) thread.scrollTop = thread.scrollHeight;
}
function openChat(c) {
  if (controller) return warn(Error("请先停止生成"));
  fold();
  chat = c;
  input.value = "";
  resize();
  render();
  input.focus();
  let last = c.at(-1);
  if (
    last?.nonce &&
    (!last.receipt || ["open", "review"].includes(last.receipt.state))
  )
    lookup(last);
}
function branch(run) {
  if (controller) return;

  if (run && !confirm("将发起新请求，按当前模型重新计费。继续吗？")) return;
  let question = chat.at(-2).content;
  chat = chat.slice(0, -2);

  input.value = question;
  resize();
  render();
  input.focus();
  if (run) send();
}
const receiptVersions = new WeakMap();
async function query(m) {
  const version = (receiptVersions.get(m) || 0) + 1;
  receiptVersions.set(m, version);
  const [r] = await call("/v1/receipts?nonce=" + encodeURIComponent(m.nonce));
  if (receiptVersions.get(m) !== version) return m.receipt || r;
  if (r) m.receipt = r;
  return r;
}
async function lookup(m, show = false) {
  try {
    const r = await query(m);
    if (!r) {
      if (show) warn(Error("未查询到已受理记录，可以使用原编号重试。"));
      return;
    }
    save();
    if (!controller) updateMessage(m);
    if (show) detail(r);
  } catch (e) {
    if (show) warn(e);
  }
}
async function retry(m) {
  if (controller || m !== chat.at(-1)) return;
  let current = chat;
  try {
    if (await query(m)) {
      save();
      if (current === chat) {
        render();
        detail(m.receipt);
      }
      return;
    }
    if (current === chat && m === chat.at(-1) && !controller) await request(m);
  } catch (e) {
    warn(e);
  }
}
by("new").onclick = () => openChat([]);
function resize() {
  input.style.height = "auto";
  input.style.height = Math.min(180, Math.max(62, input.scrollHeight)) + "px";
}
input.oninput = resize;
input.onkeydown = (e) => {
  if (!e.isComposing && e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (!controller) send();
  }
};
by("send").onclick = () => (controller ? controller.abort() : send());
function send() {
  let text = input.value.trim();
  if (!text || !me || controller) return;
  if (
    chat.at(-1)?.issue &&
    chat.at(-2)?.content === text &&
    !confirm("这会创建新请求并可能再次扣费。建议先查看原请求状态。仍要继续？")
  )
    return;
  const i = chats.indexOf(chat);
  if (i >= 0) chats.splice(i, 1);
  chats.unshift(chat);
  const m = {
    role: "assistant",
    model: picked(),
    nonce: crypto.randomUUID(),
    content: "",
    issue: "上次请求中断，请先查询状态。",
  };
  chat.push({ role: "user", content: text }, m);
  input.value = "";
  resize();
  request(m);
}
// Never replay a generation here. Only poll the original receipt, briefly.
async function syncBill(m, account) {
  const firstBalance = refresh().catch(() => {});
  try {
    let r = await query(m);
    for (const ms of [350, 1200]) {
      if (r && r.state !== "open") break;
      await new Promise((resolve) => setTimeout(resolve, ms));
      if (profile !== account) return;
      r = await query(m);
      if (r && r.state !== "open") void refresh().catch(() => {});
    }
    if (profile === account && r) {
      save();
      if (!controller || chat.at(-1) !== m) updateMessage(m);
    }
  } catch {
    /* Receipt remains accessible via the manual lookup button. */
  }
  await firstBalance;
}
async function request(m) {
  controller = new AbortController();
  save();
  render();
  by("send").textContent = "■";
  by("send").title = "停止";
  by("model").disabled = true;
  let a = thread.lastElementChild;
  a.textContent = "正在生成…";
  let result = "",
    frame;
  const paint = () => {
    frame = null;
    const follow =
      thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90;
    a.textContent = result;
    if (follow) thread.scrollTop = thread.scrollHeight;
  };
  try {
    const messages = chat
      .slice(0, -1)
      .filter(
        (x, i) =>
          x.content &&
          (x.role !== "user" || i === chat.length - 2 || chat[i + 1]?.content),
      )
      .map(({ role, content }) => ({ role, content }));
    let r = await call(
      "/v1/messages",
      "POST",
      { model: m.model, max_tokens: 2048, stream: true, messages },
      controller.signal,
      m.nonce,
    );
    let buf = "",
      done = false;
    for await (const chunk of r.body.pipeThrough(new TextDecoderStream())) {
      let lines = (buf + chunk).split("\n");
      buf = lines.pop();
      for (const line of lines)
        if (line.startsWith("data:")) {
          let event = JSON.parse(line.slice(5));
          if (event.type === "error") throw Error("服务中断，已保留收到的部分");
          if (event.type === "message_stop") done = true;
          if (event.delta?.text) result += event.delta.text;
        }
      if (result && !frame) frame = requestAnimationFrame(paint);
    }
    if (!done || !result) throw Error("未收到完整回复");
    m.issue = "";
  } catch (e) {
    m.issue =
      e.name === "AbortError"
        ? "已停止生成"
        : e instanceof TypeError
          ? "连接中断，已保留收到的内容，请先查看扣费状态。"
          : e.message;
  } finally {
    cancelAnimationFrame(frame);
    m.content = result;
    controller = null;
    by("model").disabled = false;
    by("send").innerHTML = icon("up");
    by("send").title = "发送";
    updateMessage(m);
    save();
    void syncBill(m, profile);
  }
}

refresh().catch(login);
by("insights").onclick = () =>
  window.showInsights(false, (period) => call("/v1/insights?period=" + period));
