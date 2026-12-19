import { marked } from "marked";
import purify from "dompurify";
import hl from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";
import javascript from "highlight.js/lib/languages/javascript";
import typescript from "highlight.js/lib/languages/typescript";
import java from "highlight.js/lib/languages/java";
import sql from "highlight.js/lib/languages/sql";
import json from "highlight.js/lib/languages/json";
import bash from "highlight.js/lib/languages/bash";
import cpp from "highlight.js/lib/languages/cpp";
import go from "highlight.js/lib/languages/go";
import xml from "highlight.js/lib/languages/xml";
import css from "highlight.js/lib/languages/css";
for (const [k, v] of Object.entries({
  python,
  javascript,
  typescript,
  java,
  sql,
  json,
  bash,
  cpp,
  go,
  xml,
  css,
}))
  hl.registerLanguage(k, v);
const tags =
  "p h1 h2 h3 h4 h5 h6 ol ul li strong em del hr br blockquote table thead tbody tr th td code pre a".split(
    " ",
  );
window.renderAnswer = (el, text, copy) => {
  if (text.length > 180000) {
    el.textContent = text;
    return;
  }
  try {
    const fragment = purify.sanitize(
      marked.parse(text, { async: false, breaks: true }),
      {
        RETURN_DOM_FRAGMENT: true,
        ALLOWED_TAGS: tags,
        ALLOWED_ATTR: ["href", "class"],
        ALLOW_DATA_ATTR: false,
        ALLOW_ARIA_ATTR: false,
      },
    );
    for (const a of fragment.querySelectorAll("a")) {
      if (!/^https?:\/\//i.test(a.getAttribute("href") || ""))
        a.removeAttribute("href");
      a.target = "_blank";
      a.rel = "noopener noreferrer nofollow";
    }
    for (const node of fragment.querySelectorAll("[class]"))
      if (node.tagName !== "CODE" || !/^language-[\w+-]+$/.test(node.className))
        node.removeAttribute("class");
    for (const code of fragment.querySelectorAll("pre > code")) {
      const raw = code.textContent,
        lang = code.className.replace(/^language-/, "").toLowerCase();
      if (raw.length < 32000 && hl.getLanguage(lang))
        code.innerHTML = hl.highlight(raw, {
          language: lang,
          ignoreIllegals: true,
        }).value;
      const wrap = document.createElement("div"),
        top = document.createElement("div"),
        button = document.createElement("button");
      wrap.className = "snippet";
      top.className = "row";
      top.textContent = lang || "text";
      button.textContent = "复制代码";
      button.className = "push";
      button.onclick = () => copy(raw, button);
      const pre = code.parentNode;
      pre.replaceWith(wrap);
      top.append(button);
      wrap.append(top, pre);
    }
    el.replaceChildren(fragment);
  } catch {
    el.textContent = text;
  }
};
