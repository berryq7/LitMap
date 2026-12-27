/* 交互动效：转场、错峰入场、布局动画、拖拽、磁吸、悬停预览。纯展示层。 */
(function () {
  "use strict";
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const fine = matchMedia("(hover: hover) and (pointer: fine)").matches;
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const SPRING = "cubic-bezier(.34,1.4,.5,1)", EASE = "cubic-bezier(.22,1,.36,1)";
  const store = {
    get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* ignore */ } }
  };
  const anim = (el, frames, o) => { if (!reduce && el.animate) return el.animate(frames, o); };
  const FX = window.LitFX = { rerender: null, decision: null };

  /* 页面转场：旧页面淡出上移，新页面接上，约 0.4 秒 */
  FX.go = update => {
    // 不再用 document.startViewTransition：它每次要整页截图（旧/新两个快照），
    // 在插画+等高线+噪点的页面上会明显卡一下。改为只对 #content 做轻量过渡。
    update();
    if (window.scrollY > 0) window.scrollTo(0, 0);
    const m = document.getElementById("content");
    anim(m, [{ opacity: .3, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: EASE });
  };

  /* 错峰入场 + 布局动画 */
  let page = null, before = new Map();
  FX.before = () => {
    before = new Map($$("#content [data-flip]").map(el => [el.dataset.flip, { el, rect: el.getBoundingClientRect() }]));
  };
  function ghost(o, to) {
    const g = o.el.cloneNode(true), r = o.rect;
    g.removeAttribute("data-flip"); $$("[id]", g).forEach(x => x.removeAttribute("id")); g.setAttribute("aria-hidden", "true");
    Object.assign(g.style, { position: "fixed", left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px", margin: 0, pointerEvents: "none", zIndex: 40, translate: "none", rotate: "none" });
    document.body.appendChild(g);
    const a = anim(g, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: to }], { duration: 300, easing: EASE, fill: "forwards" });
    if (a) a.onfinish = () => g.remove(); else g.remove();
  }
  FX.after = () => {
    const now = document.body.dataset.view, changed = now !== page;
    page = now;
    hidePreview();
    if (changed) {
      $$("#content > :not(.screen-root), #content > .screen-root > *, #content .project-item").filter(el => !el.hasAttribute("data-no-enter")).forEach((el, i) =>
        anim(el, [{ opacity: 0, transform: "translateY(10px)" }, { opacity: 1, transform: "none" }], { duration: 420, delay: Math.min(i, 6) * 26, easing: EASE, fill: "backwards" }));
      return;
    }
    const seen = new Set();
    let fresh = 0;
    $$("#content [data-flip]").forEach(el => {
      const key = el.dataset.flip, o = before.get(key), r = el.getBoundingClientRect();
      seen.add(key);
      if (!o) return anim(el, [{ opacity: 0, transform: "translateY(18px) scale(.98)" }, { opacity: 1, transform: "none" }], { duration: 340, delay: fresh++ * 50, easing: EASE, fill: "backwards" });
      const dx = o.rect.left - r.left, dy = o.rect.top - r.top;
      if (Math.abs(dx) + Math.abs(dy) > 1) anim(el, [{ transform: "translate(" + dx + "px," + dy + "px)" }, { transform: "none" }], { duration: 380, easing: EASE });
    });
    const out = { Include: "translateX(60%) rotate(8deg)", Exclude: "translateX(-60%) rotate(-8deg)", Unclear: "translateY(-40%)" };
    before.forEach((o, key) => { if (!seen.has(key)) ghost(o, (key.startsWith("rec-") && out[FX.decision]) || "scale(.94)"); });
    FX.decision = null;
  };

  /* 项目排序 */
  const MODES = [["recent", "最近"], ["name", "名称"], ["count", "文献数"], ["manual", "我的顺序"]];
  FX.sort = list => {
    const mode = store.get("litmap_sort", "recent"), order = store.get("litmap_order", []);
    const rank = x => order.indexOf(x.id);
    if (mode === "name") return list.slice().sort((a, b) => a.name.localeCompare(b.name, "zh"));
    if (mode === "count") return list.slice().sort((a, b) => b.records.length - a.records.length);
    if (mode === "manual") return list.slice().sort((a, b) => rank(a) - rank(b));
    return list;
  };
  FX.sortBar = () => '<div class="tabs fx-sort" role="group" aria-label="项目排序">' + MODES.map(([k, t]) =>
    '<button type="button" class="tab' + (store.get("litmap_sort", "recent") === k ? " active" : "") + '" data-sort="' + k + '">' + t + '</button>').join("") + '</div>';
  const saveOrder = () => {
    store.set("litmap_order", $$("#content .project-item").map(x => x.dataset.id));
    store.set("litmap_sort", "manual");
    $$("[data-sort]").forEach(b => b.classList.toggle("active", b.dataset.sort === "manual"));
  };
  /* 把一行插到新位置，其余行平滑让位 */
  function move(row, ref) {
    const rows = $$("#content .project-item"), tops = new Map(rows.map(x => [x, x.getBoundingClientRect().top]));
    row.parentNode.insertBefore(row, ref);
    rows.forEach(x => { const d = tops.get(x) - x.getBoundingClientRect().top; if (x !== row && d) anim(x, [{ transform: "translateY(" + d + "px)" }, { transform: "none" }], { duration: 220, easing: EASE }); });
  }
  document.addEventListener("click", e => {
    const s = e.target.closest("[data-sort]");
    if (s && FX.rerender) { store.set("litmap_sort", s.dataset.sort); FX.rerender(); }
  });
  document.addEventListener("keydown", e => {
    const g = e.target.closest && e.target.closest(".grip");
    if (!g || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    const row = g.closest(".project-item"), other = e.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling;
    if (!other || !other.classList.contains("project-item")) return;
    move(row, e.key === "ArrowUp" ? other : other.nextSibling); saveOrder(); g.focus();
  });

  /* 拖拽：项目排序、文献卡片左右上滑 */
  let drag = null;
  document.addEventListener("pointerdown", e => {
    if (e.button) return;
    const grip = e.target.closest(".grip"), head = e.target.closest(".record .screen-pin-top");
    if (grip) drag = { type: "row", row: grip.closest(".project-item"), y: e.clientY };
    else if (head && !e.target.closest("a,button,input,mark")) drag = { type: "card", card: head.closest(".record"), x: e.clientX, y: e.clientY, d: null };
    else return;
    e.preventDefault(); hidePreview(); document.body.classList.add("fx-dragging");
  });
  document.addEventListener("pointermove", e => {
    if (!drag) return;
    if (drag.type === "row") {
      const row = drag.row; row.classList.add("lifted");
      const prev = row.previousElementSibling, next = row.nextElementSibling;
      const mid = el => { const r = el.getBoundingClientRect(); return r.top + r.height / 2; };
      if (prev && prev.classList.contains("project-item") && e.clientY < mid(prev)) move(row, prev);
      else if (next && next.classList.contains("project-item") && e.clientY > mid(next)) move(row, next.nextSibling);
      return;
    }
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y, c = drag.card;
    drag.d = dx > 130 ? "Include" : dx < -130 ? "Exclude" : (dy < -90 && Math.abs(dx) < 90) ? "Unclear" : null;
    c.style.translate = dx + "px " + Math.min(0, dy) + "px"; c.style.rotate = dx / 60 + "deg";
    if (drag.d) c.dataset.swipe = { Include: "松手：纳入", Exclude: "松手：排除", Unclear: "松手：存疑" }[drag.d];
    else delete c.dataset.swipe;
  });
  function drop(cancel) {
    if (!drag) return;
    const d = drag; drag = null; document.body.classList.remove("fx-dragging");
    if (d.type === "row") { if (d.row.classList.contains("lifted")) { d.row.classList.remove("lifted"); saveOrder(); } return; }
    const c = d.card, from = { translate: c.style.translate || "0px", rotate: c.style.rotate || "0deg" };
    const b = !cancel && d.d && c.querySelector('[data-decide="' + d.d + '"]');
    delete c.dataset.swipe;
    if (b && !b.disabled) b.click();
    if (c.isConnected) { c.style.translate = c.style.rotate = ""; anim(c, [from, { translate: "0px", rotate: "0deg" }], { duration: 380, easing: SPRING }); }
  }
  document.addEventListener("pointerup", () => drop(false));
  document.addEventListener("pointercancel", () => drop(true));
  document.addEventListener("click", e => { const b = e.target.closest("[data-decide]"); if (b) FX.decision = b.dataset.decide; }, true);
  document.addEventListener("keydown", e => { const d = { i: "Include", e: "Exclude", u: "Unclear" }[String(e.key).toLowerCase()]; if (d) FX.decision = d; }, true);

  /* 主题滑块：可点可拖 */
  FX.themeSwitch = (el, themes, start, pick) => {
    el.innerHTML = '<span class="seg-thumb" aria-hidden="true"></span>' + themes.map((t, i) =>
      '<button type="button" role="radio" data-i="' + i + '" data-dot="' + t[0] + '"><i></i>' + t[1] + '</button>').join("");
    let down = false, at = start;
    const set = i => { at = i; el.style.setProperty("--i", i); $$("button", el).forEach((b, k) => b.setAttribute("aria-checked", k === i)); pick(i); };
    const pos = e => { const r = el.getBoundingClientRect(); return Math.max(0, Math.min(themes.length - 1, (e.clientX - r.left) / (r.width / themes.length) - .5)); };
    el.addEventListener("pointerdown", e => { down = true; el.setPointerCapture(e.pointerId); el.classList.add("grabbing"); el.style.setProperty("--i", pos(e)); });
    el.addEventListener("pointermove", e => { if (down) el.style.setProperty("--i", pos(e)); });
    el.addEventListener("pointerup", e => { if (!down) return; down = false; el.classList.remove("grabbing"); set(Math.round(pos(e))); });
    el.addEventListener("pointercancel", () => { down = false; el.classList.remove("grabbing"); set(at); });
    el.addEventListener("click", e => { const b = e.target.closest("button"); if (b && e.detail === 0) set(+b.dataset.i); });
    set(start);
  };

  /* 点击时冒一串小气泡 */
  document.addEventListener("pointerdown", e => {
    if (reduce || !e.target.closest("button.primary,.decision-btn,.project-item [data-open]")) return;
    for (let k = 0; k < 6; k++) {
      const b = document.createElement("span"), a = k / 6 * 6.283 + Math.random(), d = 22 + Math.random() * 22;
      b.className = "fx-bubble"; b.style.left = e.clientX + "px"; b.style.top = e.clientY + "px";
      b.style.width = b.style.height = 5 + Math.random() * 8 + "px";
      document.body.appendChild(b);
      b.animate([{ transform: "translate(-50%,-50%) scale(.4)", opacity: 1 }, { transform: "translate(" + Math.cos(a) * d + "px," + (Math.sin(a) * d - 14) + "px) scale(1)", opacity: 0 }], { duration: 520, easing: EASE }).onfinish = () => b.remove();
    }
  });

  /* 悬停预览 */
  let card = null;
  function hidePreview() { if (card) card.classList.remove("on"); }

  if (!fine) return;
  card = document.createElement("div"); card.className = "fx-preview"; card.setAttribute("aria-hidden", "true");
  document.addEventListener("DOMContentLoaded", () => document.body.append(card));
  let magnet = null;
  function preview(e) {
    const row = e.target.closest && e.target.closest(".project-item");
    if (!row || drag || e.target.closest("button,input")) return hidePreview();
    if (card.dataset.for !== row.dataset.id || !card.classList.contains("on")) {
      const d = row.dataset, pct = +d.n ? Math.round(+d.done / +d.n * 100) : 0;
      card.dataset.for = d.id; card.textContent = "";
      const add = (tag, text, cls) => { const x = document.createElement(tag); x.textContent = text; if (cls) x.className = cls; card.appendChild(x); return x; };
      add("b", +d.n ? pct + "%" : "新", "pct");
      add("div", +d.n ? "已筛 " + d.done + " / " + d.n + " 篇" : "还没有导入文献", "sub");
      add("div", "", "bar").style.setProperty("--p", pct + "%");
      (d.titles ? JSON.parse(d.titles) : []).forEach(t => add("p", t));
    }
    card.style.left = Math.min(e.clientX + 22, innerWidth - 292) + "px";
    card.style.top = Math.min(e.clientY + 18, innerHeight - card.offsetHeight - 12) + "px";
    card.classList.add("on");
  }
  /* 磁吸：只给当前页面最重要的那一个按钮 */
  function pull(e) {
    const b = document.querySelector("#content .hero-progress .primary") || document.querySelector("#content .hero .primary") || document.querySelector("#content .project-item [data-open]");
    if (magnet && magnet !== b) magnet.style.translate = "";
    magnet = b;
    if (!b || reduce) return;
    const r = b.getBoundingClientRect(), dx = e.clientX - (r.left + r.width / 2), dy = e.clientY - (r.top + r.height / 2);
    const near = Math.abs(dx) < r.width / 2 + 50 && Math.abs(dy) < r.height / 2 + 40;
    b.style.translate = near ? dx * .14 + "px " + dy * .22 + "px" : "";
  }
  document.addEventListener("pointermove", e => {
    if (e.pointerType !== "mouse") return;
    preview(e); pull(e);
  });
  document.documentElement.addEventListener("mouseleave", () => { hidePreview(); });
  addEventListener("scroll", hidePreview, true);
})();

/* 侧栏：按钮收起，拖动分隔条调宽 */
(function () {
  const root = document.documentElement, bar = document.querySelector(".topbar");
  if (!bar) return;
  const read = k => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } };
  const btn = document.createElement("button"), grip = document.createElement("div");
  btn.type = "button"; btn.className = "side-toggle btn-sm"; btn.textContent = "☰";
  grip.className = "side-grip"; grip.tabIndex = 0;
  grip.setAttribute("role", "separator"); grip.setAttribute("aria-orientation", "vertical"); grip.setAttribute("aria-label", "拖动调整侧栏宽度（或用左右方向键）");
  bar.prepend(btn); document.body.appendChild(grip);
  let w = +read("litmap_side") || 232;
  const width = v => { w = Math.max(180, Math.min(360, v)); root.style.setProperty("--side", w + "px"); save("litmap_side", w); };
  const off = v => { root.classList.toggle("side-off", v); btn.setAttribute("aria-label", v ? "显示侧栏" : "隐藏侧栏"); btn.title = btn.getAttribute("aria-label"); save("litmap_side_off", v ? "1" : ""); };
  width(w); off(read("litmap_side_off") === "1");
  btn.addEventListener("click", () => off(!root.classList.contains("side-off")));
  grip.addEventListener("pointerdown", e => { e.preventDefault(); grip.setPointerCapture(e.pointerId); });
  grip.addEventListener("pointermove", e => { if (grip.hasPointerCapture(e.pointerId)) width(e.clientX); });
  grip.addEventListener("keydown", e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); width(w + (e.key === "ArrowLeft" ? -16 : 16)); } });
})();
