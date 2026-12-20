// The preview and both authenticated views share the same renderer.
window.showInsights = function (admin, read, mount) {
  const panel = mount || document.createElement("dialog");
  if (!mount) {
    document.body.append(panel);
    panel.style.cssText =
      "width:min(960px,96vw);max-width:96vw;max-height:92dvh;padding:0;border:0;border-radius:20px;background:transparent;color:inherit";
    panel.setAttribute("aria-label", admin ? "利润分析" : "消费分析");
    panel.onclose = () => panel.remove();
    panel.showModal();
  }
  const host = document.createElement("div");
  panel.replaceChildren(host);
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<style>
  *{box-sizing:border-box}
  article{--bg:#fbfaf6;--paper:#fffefa;--line:#e6e2d9;--sub:#706b60;--accent:#b65435;--green:#397462;--tab:#eeeae2;--ink:#302d27;
    background:var(--bg);color:var(--ink);font:14px/1.55 system-ui,sans-serif;font-variant-numeric:tabular-nums;padding:clamp(15px,3vw,32px);border-radius:20px}
  article.dark{--bg:#232321;--paper:#2f2f2c;--line:#494943;--sub:#c2bfb5;--tab:#383834;--ink:#f2efe9;--accent:#ffac8a;--green:#96d6ba}
  header,nav,.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  h1,h2,p{margin:0}h1{font-size:25px;letter-spacing:.02em}h2{font-size:15px}small,p,footer,th{color:var(--sub);font-size:12px}
  header{margin-bottom:20px}nav{background:var(--tab);padding:4px;border-radius:11px;gap:1px;margin-left:auto}
  button{background:none;color:inherit;font:inherit;font-size:13px;border:0;cursor:pointer;padding:6px 13px;border-radius:8px}
  button:hover,button[aria-pressed=true]{background:var(--paper);box-shadow:0 1px 4px #33251014}
  #close{font-size:20px;color:var(--sub)}
  section,.cards{background:var(--paper);border:1px solid var(--line);border-radius:16px;margin-bottom:14px;padding:18px 21px}
  .cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
  strong{display:block;font-size:clamp(19px,2.2vw,28px);font-weight:560;letter-spacing:-.03em;overflow-wrap:anywhere}
  .cards div:first-child strong,.loss{color:var(--accent)}.gain{color:var(--green)}
  .row{justify-content:space-between}#chart{height:144px;display:flex;align-items:stretch;gap:2px;margin-top:14px;background:repeating-linear-gradient(to top,var(--line) 0 1px,transparent 1px 33.33%)}
  .bar{flex:1;min-width:0;padding:0;display:flex;align-items:end;justify-content:center;border-radius:4px}
  .bar:hover,.bar:focus-visible{background:var(--tab)}
  i{background:#c96b49;display:block;width:66%;max-width:34px;border-radius:4px 4px 0 0}
  i b{display:block;background:#82a79b;border-radius:4px 4px 0 0}
  .axis{margin:6px 0 9px}.axis small{flex:1;text-align:center;font-size:11px}.axis{gap:0;flex-wrap:nowrap}
  #point{min-height:19px;color:var(--sub);font-size:12px}
  .scroll{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:13px}
  th,td{padding:10px 8px;text-align:right;border-bottom:1px solid var(--line);font-weight:400}
  th:first-child,td:first-child{text-align:left;padding-left:0}tr:last-child td{border:none}
  footer{line-height:1.85} .empty{padding:20px 0;text-align:center}
  @media(max-width:620px){.cards{grid-template-columns:1fr 1fr}section,.cards{padding:14px}header nav{order:3;width:100%}nav button{flex:1;padding:6px}#close{margin-left:auto}h1{font-size:22px}.axis small{font-size:10px}#chart{height:110px}}
  </style><article><header><div><h1></h1><small id="range"></small></div><nav></nav></header><div id="data" aria-live="polite"></div></article>`;
  const get = (s) => root.querySelector(s);
  const add = (parent, tag, text, cls) => {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (cls) e.className = cls;
    parent.append(e);
    return e;
  };
  if (document.body.dataset.mgTheme === "dark")
    get("article").className = "dark";
  get("h1").textContent = admin ? "利润分析" : "消费分析";
  if (!mount) {
    const close = add(get("header"), "button", "×");
    close.id = "close";
    close.setAttribute("aria-label", "关闭");
    close.onclick = () => panel.close();
    close.focus();
  }
  const data = get("#data"),
    nav = get("nav");
  const money = (v) =>
    (v < 0 ? "−" : "") +
    "¥" +
    (Math.abs(v) / 1e6).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: Math.abs(v) < 10000 ? 6 : 2,
    });
  const pct = (a, b) => (b ? ((100 * a) / b).toFixed(1) + "%" : "—");
  const count = (x) => x.toLocaleString("zh-CN");
  let seq = 0,
    tab = "members";
  function render(d) {
    const t = d.total,
      days = d.trend,
      avg = t.amount / days.length;
    get("#range").textContent =
      days[0].label + " – " + days.at(-1).label + " · UTC";
    data.replaceChildren();
    const cards = add(data, "div", null, "cards");
    const values = admin
      ? [
          ["已结算收入", money(t.amount)],
          ["API 成本", money(t.cost)],
          ["毛利", money(t.profit)],
          ["毛利率", pct(t.profit, t.amount)],
        ]
      : [
          ["累计消费", money(t.amount)],
          ["日均消费", money(avg)],
          ["当前可用余额", money(d.available)],
          ["预计可用", avg ? Math.floor(d.available / avg) + " 天" : "—"],
        ];
    for (const [label, value] of values) {
      const cell = add(cards, "div");
      add(cell, "small", label);
      add(
        cell,
        "strong",
        value,
        admin && label.startsWith("毛") ? (t.profit < 0 ? "loss" : "gain") : "",
      );
    }
    const chart = add(data, "section"),
      head = add(chart, "div", null, "row");
    add(head, "h2", admin ? "收入与成本" : "每日消费");
    const legend = add(head, "small");
    add(legend, "span", "● " + (admin ? "收入" : "消费")).style.color =
      "var(--accent)";
    if (admin) add(legend, "span", "　● 成本").style.color = "var(--green)";
    const area = add(chart, "div");
    area.id = "chart";
    const axis = add(chart, "div", null, "row axis"),
      point = add(chart, "div");
    point.id = "point";
    const max = Math.max(
      1,
      ...days.map((x) => Math.max(x.amount, x.cost || 0)),
    );
    days.forEach((x, j) => {
      const msg =
        x.label.slice(5) +
        "　" +
        (admin ? "收入 " : "消费 ") +
        money(x.amount) +
        (admin ? "　成本 " + money(x.cost) + "　毛利 " + money(x.profit) : "") +
        "　" +
        x.requests +
        " 笔";
      const btn = add(area, "button", null, "bar");
      btn.setAttribute("aria-label", msg);
      for (const v of admin ? [x.amount, x.cost] : [x.amount]) {
        const bar = add(btn, "i");
        bar.style.height = v ? Math.max(1, (v / max) * 100) + "%" : "0";
        if (btn.children.length === 2) bar.style.background = "#82a79b";
      }
      const show = () => (point.textContent = msg);
      btn.onclick = btn.onfocus = btn.onmouseenter = show;
      if (j === days.length - 1) show();
      add(
        axis,
        "small",
        days.length <= 7
          ? x.label.slice(5)
          : j % Math.ceil(days.length / 6) === 0
            ? x.label.slice(-2)
            : "",
      );
    });
    const details = add(data, "section"),
      row = add(details, "div", null, "row");
    add(
      row,
      "h2",
      count(t.requests) + " 笔结算 · " + count(t.tokens) + " Tokens",
    );
    const tabs = add(row, "nav"),
      scroll = add(details, "div", null, "scroll");
    function table() {
      tabs.replaceChildren();
      scroll.replaceChildren();
      if (admin)
        for (const [key, name] of [
          ["members", "按成员"],
          ["models", "按模型"],
        ]) {
          const b = add(tabs, "button", name);
          b.setAttribute("aria-pressed", tab === key);
          b.onclick = () => {
            tab = key;
            table();
          };
        }
      else {
        tabs.hidden = true;
        tabs.style.display = "none";
        tab = "models";
      }
      if (!d[tab].length) {
        add(scroll, "p", "所选期间暂无已结算请求", "empty");
        return;
      }
      const grid = add(scroll, "table"),
        tr = add(add(grid, "thead"), "tr");
      for (const s of [
        tab === "models" ? "模型" : "成员",
        "笔数",
        "Tokens",
        ...(admin ? ["收入", "成本", "毛利", "毛利率"] : ["消费", "占比"]),
      ])
        add(tr, "th", s);
      const body = add(grid, "tbody");
      for (const x of d[tab]) {
        const line = add(body, "tr");
        for (const s of [
          x.label,
          count(x.requests),
          count(x.tokens),
          money(x.amount),
          ...(admin
            ? [money(x.cost), money(x.profit), pct(x.profit, x.amount)]
            : [pct(x.amount, t.amount)]),
        ])
          add(line, "td", s);
        if (admin) line.children[5].className = x.profit < 0 ? "loss" : "gain";
      }
    }
    table();
    add(
      data,
      "footer",
      `期间未结算 ${d.pending} 笔 · 冻结 ${money(d.held)}。按请求发起日统计，含今日。\n` +
        (admin
          ? "收入仅计实际扣款。成本按请求时的定价和汇率折算，毛利未扣服务器、支付等费用。"
          : "日均包含零消费日。预计天数按当前可用余额和期间日均消费估算，未计每日或每月限额。"),
    );
  }
  async function load(key) {
    const id = ++seq;
    for (const b of nav.children)
      b.setAttribute("aria-pressed", b.value === key);
    data.textContent = "正在读取账单…";
    get("#range").textContent = "";
    try {
      const d = await read(key);
      if (seq === id) render(d);
    } catch (e) {
      if (seq === id) {
        data.textContent = e.message + " ";
        add(data, "button", "重试").onclick = () => load(key);
      }
    }
  }
  for (const [key, name] of [
    ["7", "近 7 天"],
    ["month", "本月"],
    ["30", "近 30 天"],
  ]) {
    const b = add(nav, "button", name);
    b.value = key;
    b.onclick = () => load(key);
  }
  load("month");
};
