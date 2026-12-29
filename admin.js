const $ = (id) => document.getElementById(id),
  modal = document.querySelector("dialog"),
  body = $("body"),
  set = (id, v) => ($(id).textContent = v),
  usd = (v) =>
    "$" +
    v.toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 6,
    }),
  num = (v) => v.toLocaleString("en-US");
let stats, users, mutationPending = false;
function pop(title, html, lock = false) {
  modal.querySelector("h2").textContent = title;
  body.innerHTML = html;
  set("err", "");
  $("close").hidden = lock;
  modal.oncancel = (e) => {
    if (lock) e.preventDefault();
  };
  if (!modal.open) modal.showModal();
}
$("close").onclick = () => modal.close();
modal.onclose = () => {
  if (!modal.open) body.replaceChildren();
};
function error(e) {
  if (!modal.open) pop("操作失败", "");
  set("err", e.message);
}
async function api(path, method = "GET", data) {
  const r = await fetch("/admin/" + path, {
    method,
    cache: "no-store",
    headers: {
      "X-MG": "1",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(data),
  });
  if (!r.ok) {
    if (r.status === 401 || r.status === 403) {
      document.querySelector("main").hidden = true;
      login();
    }
    throw Error((await r.json()).detail || "请求失败");
  }
  return r.json();
}
function login() {
  pop(
    "管理员登录",
    '<p>输入管理密码和身份验证器中的六位动态码。</p><form><input type=password required placeholder="管理员密码" autocomplete=current-password><input required inputmode=numeric maxlength=6 placeholder="动态验证码" autocomplete=one-time-code><button class="primary">进入管理后台</button></form>',
    true,
  );
  body.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    let f = e.target.elements;
    try {
      await api("login", "POST", {
        password: f[0].value,
        code: f[1].value.trim(),
      });
      await load();
      modal.close();
    } catch (e) {
      error(e);
    }
  };
}
function meter(n, cap) {
  return (
    usd(n) +
    ' <small style="display:inline">/ ' +
    usd(cap) +
    '</small><div class="track"><div style="width:' +
    Math.min(100, (n / cap) * 100) +
    "%;background:" +
    (n >= cap * 0.8 ? "#c36849" : "#7d9072") +
    '"></div></div>'
  );
}
async function load() {
  let [s, list] = await Promise.all([api("summary"), api("keys")]);
  stats = s;
  const cash = s.accounting;
  const yuan = (n) =>
    "¥" +
    n.toLocaleString("zh-CN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 6,
    });
  $("money").replaceChildren();
  for (const [title, v] of [
    ["本月消费", cash.income],
    ["模型成本估算", cash.cost],
    ["本月毛利估算", cash.margin],
    ["用户总余额", cash.balances],
  ]) {
    let d = document.createElement("div");
    d.innerHTML =
      "<small>" + title + "</small><br><strong>" + yuan(v) + "</strong>";
    $("money").append(d);
  }
  users = list;
  document.querySelector("main").hidden = false;
  let w = s.wallet,
    p = Math.min(100, (100 * w.total) / w.pool);
  set(
    "status",
    s.demo
      ? "本地演示"
      : s.breaker
        ? "上游暂停"
        : s.paused_models?.length
          ? "部分模型暂停"
          : "管理员",
  );
  set(
    "stamp",
    s.model + "　·　更新于 " + new Date().toLocaleTimeString("zh-CN"),
  );
  set("spent", usd(w.total));
  set("pool", "总预算 " + usd(w.pool));
  set("left", "剩余 " + usd(Math.max(0, w.pool - w.total)));
  set("percent", Math.round(p) + "%");
  $("ring").style.background = "conic-gradient(#c26947 " + p + "%, #efece4 0)";
  let days = Array.from(
      { length: 7 },
      (_, i) =>
        s.series.find((d) => d.day === s.day - 6 + i) || {
          day: s.day - 6 + i,
          calls: 0,
          tokens: 0,
          errors: 0,
        },
    ),
    today = days[6],
    peak = Math.max(1, ...days.map((d) => d.calls));
  for (let k of ["calls", "tokens", "errors"]) set(k, num(today[k]));
  set("week", "共 " + num(days.reduce((a, d) => a + d.calls, 0)) + " 次");
  $("chart").innerHTML = days
    .map(
      (d) =>
        "<div>" +
        num(d.calls) +
        '<i style="height:' +
        Math.max(2, (64 * d.calls) / peak) +
        'px"></i>' +
        new Date(d.day * 86400000)
          .toISOString()
          .slice(5, 10)
          .replace("-", "/") +
        "</div>",
    )
    .join("");
  set("review", "待核算 · " + s.pending);
  $("review").classList.toggle("urgent", s.pending > 0);
  set("count", list.length + " / 5");
  $("add").disabled = list.length >= 5;
  $("empty").hidden = !!list.length;
  let table = document.querySelector("tbody");
  table.replaceChildren();
  for (let u of users) {
    let tr = document.createElement("tr"),
      w = u.wallet;
    tr.innerHTML =
      '<td><div class="row" style="flex-wrap:nowrap"><span class="av"></span><div><b></b><small>#' +
      u.id +
      '</small></div></div></td><td><span class="badge ' +
      (u.enabled ? "" : "off") +
      '">' +
      (u.enabled ? "正常" : "已暂停") +
      '</span></td><td data-label="今日请求">' +
      u.calls +
      " / " +
      u.cap +
      "<small>" +
      num(u.tokens) +
      ' Token</small></td><td data-label="今日占用">' +
      meter(w.today, w.daily) +
      '</td><td data-label="本月占用">' +
      meter(w.paid + w.hold, w.monthly) +
      "</td><td><button>管理</button></td>";
    tr.querySelector("b").textContent = u.name;
    tr.querySelector("small").textContent += " · ¥" + u.cash.spendable;
    tr.querySelector(".av").textContent = Array.from(u.name)[0];
    tr.querySelector("button").onclick = () => edit(u);
    table.append(tr);
  }
}
function reveal(r) {
  pop(
    "凭据仅显示一次",
    "<p>成员名称用于网页登录。请分别保管网页密码和 API 密钥。</p>",
  );
  for (let [k, label] of [
    ["password", "网页密码"],
    ["key", "API 密钥"],
  ])
    if (r[k]) {
      let el = document.createElement("label");
      el.textContent = label;
      let field = document.createElement("input");
      field.readOnly = true;
      field.value = r[k];
      field.onclick = () => field.select();
      el.append(field);
      body.append(el);
    }
}
async function finance(u) {
  try {
    let path = "keys/" + u.id + "/funds",
      rows = await api(path);
    pop(
      "人民币钱包 · #" + u.id,
      "<p>可用 ¥" +
        u.cash.spendable +
        "　冻结 ¥" +
        u.cash.frozen +
        '</p><form><label>操作　<select><option>充值</option><option>退款</option></select></label><input required type=number min=0.01 step=0.01 max=10000 placeholder="人民币金额"><input required minlength=8 maxlength=100 placeholder="唯一交易单号（8–100 位）"><button class="primary">确认入账</button></form><p>仅记录已在线下完成的交易，不会自动转账。同笔业务重试请沿用同一单号。</p><h2>最近流水</h2>',
    );
    body.querySelector("form").onsubmit = (e) => {
      e.preventDefault();
      let f = e.target.elements;
      let obj = { kind: f[0].value, amount: f[1].value, ref: f[2].value };
      if (confirm("确认已完成" + obj.kind + " ¥" + obj.amount + "？"))
        mutate(path, "POST", obj);
    };
    for (let row of rows) {
      let p = document.createElement("p");
      p.className = "section";
      p.textContent =
        new Date(row.ts * 1000).toLocaleString() +
        " · " +
        row.kind +
        " ¥" +
        row.amount +
        " · " +
        row.ref;
      body.append(p);
    }
  } catch (e) {
    error(e);
  }
}
$("audit").onclick = async () => {
  $("more-actions").open = false;
  try {
    let rows = await api("events");
    pop("最近操作", "");
    for (let row of rows) {
      let p = document.createElement("p");
      p.textContent =
        new Date(row.ts * 1000).toLocaleString() +
        " · #" +
        row.uid +
        " · " +
        row.action;
      body.append(p);
    }
  } catch (e) {
    error(e);
  }
};
async function mutate(path, method, data) {
  if (mutationPending) return;
  mutationPending = true;
  try {
    let result = await api(path, method, data);
    if (result.key || result.password) reveal(result);
    else modal.close();
    await load();
  } catch (e) {
    error(e);
  } finally {
    mutationPending = false;
  }
}
function edit(u) {
  let w = u ? u.wallet : stats.defaults;
  pop(
    u ? "管理成员 · #" + u.id : "添加成员",
    (u
      ? '<div id="detail"><span>已结算 ' +
        usd(w.paid) +
        "</span><span>预扣中 " +
        usd(w.hold) +
        "</span><span>当前可用 " +
        usd(w.available) +
        "</span><span>今日异常 " +
        u.errors +
        " 次</span></div>"
      : "<p>设置个人上限。所有成员共用团队总预算。</p>") +
      '<form><label>成员名称<input required maxlength=32 placeholder="成员名称"></label><label>每日请求次数<input required type=number min=1 max=10000></label><div class="two"><label>每日预算（$）<input type=number min=0.000000001 step=any required max=10000></label><label>每月预算（$）<input type=number min=0.000000001 step=any required max=10000></label></div><button class="primary">' +
      (u ? "保存修改" : "创建并生成密钥") +
      "</button></form>" +
      (u
        ? '<div class="section row"><button class="primary" id="funds">钱包与流水</button><button id="reset">重置密码</button><button id="pause">' +
          (u.enabled ? "暂停账号" : "恢复账号") +
          '</button><button id="rotate">重置密钥</button><button id="remove" class="danger">移除</button></div><p class="small">暂停后拒绝新请求。重置密钥保留用量，旧密钥立即失效。</p>'
        : ""),
  );
  let form = body.querySelector("form"),
    f = form.elements,
    path = u ? "keys/" + u.id : "keys";
  f[0].value = u?.name || "";
  f[1].value = u?.cap || 100;
  f[2].value = w.daily;
  f[3].value = w.monthly;
  form.onsubmit = (e) => {
    e.preventDefault();
    mutate(path, u ? "PATCH" : "POST", {
      name: f[0].value,
      cap: +f[1].value,
      daily: +f[2].value,
      monthly: +f[3].value,
    });
  };
  if (u) {
    $("funds").onclick = () => finance(u);
    $("reset").onclick = () => {
      if (confirm("重置网页登录密码并结束已有网页登录？"))
        mutate(path + "/password", "POST");
    };
    $("pause").onclick = () => mutate(path, "PATCH", { active: !u.enabled });
    $("rotate").onclick = () => {
      if (confirm("重置后旧密钥将立即失效，确认继续？"))
        mutate(path + "/rotate", "POST");
    };
    $("remove").onclick = () => {
      if (
        confirm("永久移除 " + u.name + " 并吊销密钥？历史消费仍计入团队预算。")
      )
        mutate(path, "DELETE");
    };
  }
}
$("review").onclick = async () => {
  try {
    let items = await api("review");
    pop(
      "待核算请求",
      items.length
        ? "<p>请核对上游账单。核销后不可重复修改。</p>"
        : "<p>没有待核算的请求。</p>",
    );
    for (let item of items) {
      let f = document.createElement("form");
      f.className = "section";
      f.innerHTML =
        '<p></p><input required type=number min=0 step=any max=10000 placeholder="实际费用（美元）"><button>确认核销</button>';
      f.querySelector("p").textContent =
        "#" +
        item.id +
        " · " +
        (users.find((u) => u.id === item.uid)?.name || "ID " + item.uid) +
        " · " +
        usd(item.amount) +
        " · " +
        new Date(item.ts * 1000).toLocaleString() +
        " " +
        (item.request_id || "");
      f.onsubmit = (e) => {
        e.preventDefault();
        if (confirm("确认实际费用 $" + f.elements[0].value + "？"))
          mutate("review/" + item.id, "POST", {
            amount: f.elements[0].value,
          });
      };
      body.append(f);
    }
  } catch (e) {
    error(e);
  }
};
$("add").onclick = () => edit();
$("refresh").onclick = () => load().catch(error);
$("logout").onclick = async () => {
  try {
    await api("logout", "POST");
    location.reload();
  } catch (e) {
    error(e);
  }
};
load().catch((e) => {
  if (!modal.open) {
    login();
    error(e);
  }
});
$("insights").onclick = () => {
  $("more-actions").open = false;
  window.showInsights(true, (period) => api("insights?period=" + period));
};
