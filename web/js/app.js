/* LitMap app: routing, rendering, interaction. All logic lives in core.js / store.js. */
(function () {
  "use strict";
  const C = window.LitCore, S = window.LitStore, D = window.LitDemo, L = window.LitLLM, API = window.LitApi;
  const $ = id => document.getElementById(id);
  const esc = C.escapeHtml;

  const PAGES = [
    { id: "home", title: "首页｜我的综述" },
    { id: "query", title: "检索策略" },
    { id: "import", title: "导入文献池" },
    { id: "criteria", title: "筛选标准" },
    { id: "screen", title: "文献筛选" },
    { id: "validate", title: "复核分歧（可选）" },
    { id: "export", title: "结果导出" },
    { id: "map", title: "文献地图" }
  ];
  const state = { page: "home", project: null, coder: "A", screenFilter: "all", screenIdx: 0, banner: null, undo: [], ecoOn: false, ecoWC: false, strategyStatus: null, ecoPreset: null, mapData: null, discoveryReport: null, reviewHints: null, importError: null, screenPin: true };
  try { state.screenPin = localStorage.getItem("litmap_screen_pin") !== "0"; } catch (e) { /* storage unavailable */ }
  /* Collaborative backend mode (Phase 2A). Empty/inactive when opened from file://. */
  const collab = { active: false, role: null, revealed: false, revealedAt: null, progress: null, room: null, timer: null, solo: false };
  const SAMPLE_TOPICS = [
    "城市绿地连通性如何影响鸟类多样性？",
    "夜间人工光照对传粉昆虫访花行为的影响",
    "气候变化下红树林分布格局的模拟与预测",
    "社交媒体使用与青少年睡眠质量的关系",
    "人工智能辅助诊断在基层医疗中的应用效果"
  ];

  const LOCK = '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" role="img" aria-label="已锁定"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>';
  function banner(msg, kind) { const b = state.banner = msg ? { msg, kind: kind || "" } : null; renderBanner(); if (b && kind === "error") $("banner").scrollIntoView({ block: "nearest" }); if (b && kind === "ok") setTimeout(() => { if (state.banner === b) { state.banner = null; renderBanner(); } }, 3500); }
  let toastTimer = null;
  function toast(msg, undo) {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    if (undo) {
      const u = document.createElement("button"); u.type = "button"; u.textContent = "撤销";
      u.onclick = () => { el.classList.remove("show"); const b = $("btnUndo"); if (b) b.click(); };
      el.appendChild(u);
    }
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), undo ? 5000 : 1800);
  }
  function renderBanner() {
    const b = $("banner");
    if (!state.banner) { b.hidden = true; return; }
    b.hidden = false; b.className = "banner " + state.banner.kind; b.textContent = state.banner.msg;
  }
  function persist() {
    if (collab.active) return true; // collaborative projects live on the server, not in localStorage
    const res = S.save(state.project);
    if (!res.ok) {
      banner(res.quota
        ? "浏览器存储空间已满（localStorage 约 5MB）。请立即用左下角「导出项目备份」保存 JSON，或删减记录后再继续。"
        : "保存失败：" + res.error, "error");
    }
    return res.ok;
  }
  /* Session restore: only { projectId, page } in sessionStorage (cleared when tab closes).
     state.coder is never persisted so blind A/B always resumes at "A". */
  const SESSION_KEY = "litmap_session_v1";
  function saveSession() {
    try {
      if (state.project) sessionStorage.setItem(SESSION_KEY, JSON.stringify({ projectId: state.project.id, page: state.page, collab: collab.active }));
      else sessionStorage.removeItem(SESSION_KEY);
    } catch (e) { /* sessionStorage unavailable: silently skip */ }
  }
  function clearSession() {
    try { sessionStorage.removeItem(SESSION_KEY); } catch (e) { /* ignore */ }
  }
  function restoreSession() {
    try {
      const raw = sessionStorage.getItem(SESSION_KEY);
      if (!raw) return false;
      const s = JSON.parse(raw);
      if (s && s.collab) { state._collabPage = s.page; return false; } // collaborative session is restored from the server token
      const proj = s && s.projectId ? S.get(s.projectId) : null;
      if (!proj) { clearSession(); return false; }
      state.project = proj;
      state.coder = "A";
      state.page = PAGES.some(pg => pg.id === s.page) ? s.page : "home";
      return true;
    } catch (e) { clearSession(); return false; }
  }
  function switchPage(id) {
    if (!state.project && id !== "home") { banner("请先新建或打开一个项目。", "error"); return; }
    state.figPage = null; state.figPick = null;
    window.LitFX.go(() => { state.page = id; state.screenIdx = 0; saveSession(); render(); });
  }
  function openProject(id) {
    state.project = S.get(id);
    state.coder = "A";
    state.screenFilter = "all";
    state.undo = [];
    resetDiscoveryState();
    state.importError = null;
    collab.active = false; collab.revealed = false; collab.progress = null; collab.role = null; collab.solo = false;
    banner(null);
    switchPage("query"); // 进入项目后直接到第 1 步
  }
  /* Read-only research-question banner shown at the top of Steps 3-6. */
  function queryBanner() {
    const q = state.project && state.project.query && state.project.query.question;
    if (!q) return "";
    return '<div class="card qbanner" style="padding:12px 16px">' +
      '<div class="row tight" style="align-items:center;justify-content:space-between">' +
      '<div style="min-width:0"><span class="muted">当前研究问题</span><div style="font-weight:600">' + esc(q) + '</div></div>' +
      '<button class="btn-sm" data-page="query">← 回看检索式</button></div></div>';
  }

  /* 一个人做综述：本机项目且没有第二人的标注，或服务器端单人项目（无 B 成员） */
  const isSolo = p => (!collab.active && !Object.keys(p.labels.B).length) || (collab.active && collab.solo);

  /* 高亮关键词归一化：去掉 WoS 截词符 * / 引号 / markdown 加粗，否则永远匹配不上。 */
  function cleanKw(term) {
    let s = String(term == null ? "" : term).trim();
    s = s.replace(/^\*{1,2}/, "").replace(/\*{1,2}$/, "").trim();
    s = s.replace(/^["'`]+/, "").replace(/["'`]+$/, "").trim();
    s = s.replace(/[*$]/g, "");
    return s.replace(/\s+/g, " ").trim();
  }
  function cleanKwList(terms) {
    const seen = new Set(), out = [];
    for (const t of (terms || [])) {
      const s = cleanKw(t);
      if (!s || s.length < 2 || seen.has(s)) continue;
      seen.add(s); out.push(s);
    }
    return out;
  }

  /* 从已保存的 TS= 检索式里抽英文候选词（给高亮词用；不依赖 concepts 的语言） */
  function tsTermsForHighlight(ts) {
    const s = String(ts || "").replace(/TS\s*=/gi, " ");
    const toks = s.split(/\(|\)|\bAND\b|\bOR\b|\bNOT\b|\bNEAR\/\d+\b|[,;]/i).map(x => x.trim())
      .map(x => x.replace(/^"+|"+$/g, "").replace(/\*/g, "").trim())
      .filter(x => x.length > 1 && !/[\u3400-\u9fff]/.test(x));
    return Array.from(new Set(toks));
  }
  const AI_PILL = '<span class="pill Include">AI 生成</span>';
  const isDemoPool = () => !!(state.project && state.project.importInfo && /^demo_wos\.txt$/i.test(state.project.importInfo.filename || ""));
  function humanSize(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / (1024 * 1024)).toFixed(1) + " MB";
  }
  const MAX_IMPORT_BYTES = 20 * 1024 * 1024;
  const doiLink = r => r && r.doi
    ? '<a href="https://doi.org/' + encodeURIComponent(r.doi) + '" target="_blank" rel="noopener noreferrer">DOI 原文 ↗</a>'
    : '<span class="muted">无 DOI</span>';
  const finalDecision = (p, r) => (p.arbitration[r.rec_id] || {}).decision ||
    (p.labels.B[r.rec_id] || {}).decision || (p.labels.A[r.rec_id] || {}).decision || "";
  const mapDataSig = p => p.records.filter(r => finalDecision(p, r) === "Include").map(r => r.rec_id).join("|");
  const docIconSvg = () => '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h5"/></svg>';

  /* ---------- shell ---------- */
  function render() {
    const p = state.project;
    document.body.dataset.view = state.page;
    $("projectChip").textContent = p ? p.name : "未打开项目";
    $("pageTitle").textContent = (PAGES.find(x => x.id === state.page) || {}).title || "";
    const counts = !p ? "" : (collab.active && collab.progress && !collab.solo
      ? 'A ' + collab.progress.labeled.A + ' / B ' + collab.progress.labeled.B + ' 已标注' + (collab.revealed ? ' · 已揭盲' : ' · 盲态') + (collab.role ? ' · 你是 ' + collab.role : '')
      : isSolo(p) ? '已筛 ' + Object.keys(p.labels.A).length + ' 条'
      : 'A ' + Object.keys(p.labels.A).length + ' / B ' + Object.keys(p.labels.B).length + ' 已标注');
    $("topbarRight").innerHTML = p
      ? '<span class="muted">' + p.records.length + ' 条记录 · ' + counts + '</span>'
      : "";
    const n = p ? p.records.length : 0;
    const marked = !p ? 0 : collab.active && collab.progress && !collab.solo ? (collab.progress.labeled.A + collab.progress.labeled.B) / 2
      : isSolo(p) ? Object.keys(p.labels.A).length : (Object.keys(p.labels.A).length + Object.keys(p.labels.B).length) / 2;
    document.querySelector(".topbar").style.setProperty("--done", (n ? Math.min(100, marked / n * 100) : 0) + "%");
    $("nav").innerHTML = PAGES.map((pg, i) => {
      const disabled = (!p && i > 0) ? " disabled" : "";
      const active = state.page === pg.id ? " active" : "";
      const n = p ? p.records.length : 0;
      const done = p && ((pg.id === "home") || (pg.id === "import" && n > 0) || (pg.id === "screen" && n > 0 && Object.keys(p.labels.A).length >= n && (isSolo(p) || Object.keys(p.labels.B).length >= n))) ? " done" : "";
      return '<button class="nav-item' + active + disabled + done + '" data-page="' + pg.id + '"><span class="nav-num">' + (i || "·") + '</span>' + esc(pg.title.split("｜")[0]) + '</button>';
    }).join("");
    renderBanner();
    const fn = ({ home: viewHome, query: viewQuery, import: viewImport, criteria: viewCriteria,
      screen: viewScreen, validate: viewValidate, export: viewExport, map: viewMap })[state.page];
    let html = fn ? fn() : "";
    if (["import", "criteria", "screen", "validate"].includes(state.page)) html = queryBanner() + html;
    disposeMapCharts();
    document.title = (PAGES.find(x => x.id === state.page) || {}).title.split("｜")[0] + " · LitMap";
    const box = $("content"), oldAbs = box.querySelector(".screen-pin-abs");
    const keep = oldAbs && { rec: oldAbs.dataset.rec, top: oldAbs.scrollTop };
    const focusKey = focusSelector(document.activeElement);
    window.LitFX.before();
    box.innerHTML = html;
    insertPageHero();
    if (state.page === "map" && !state.figPage) enhanceMapPanels();
    if (state.page === "screen") {
      bindScreenKeys(); paintMarks();
      const abs = box.querySelector(".screen-pin-abs");
      if (abs && keep && abs.dataset.rec === keep.rec) abs.scrollTop = keep.top;
    }
    if (focusKey) { const el = box.querySelector(focusKey); if (el) el.focus({ preventScroll: true }); }
    window.LitFX.after();
    if (state.page === "map") { drawMapCharts(); drawFigureCharts(); drawFigPage(); }
    if (state.page === "home") mountWoodland();
    if (state.page === "home") bindHeroArt3D();
    runHeroFlip();
    bindReveal();
  }

  /* Re-rendering replaces the DOM; remember which button had keyboard focus. */
  function focusSelector(el) {
    if (!el || el.tagName !== "BUTTON" || !$("content").contains(el)) return "";
    if (el.id) return "#" + el.id;
    const key = ["data-decide", "data-sfilter", "data-coder"].find(k => el.hasAttribute(k));
    return key ? "[" + key + '="' + el.getAttribute(key) + '"]' : "";
  }

  /* ---------- 0. home ---------- */
  const renameForm = (name, id) => '<div class="row tight"><input type="text" id="renameBox" aria-label="项目名称" value="' + esc(name) + '">' +
    '<button class="btn-sm" data-rename-save="' + esc(id) + '">保存</button><button class="btn-sm" data-rename-cancel="1">取消</button></div>';
  /* Name and creation date of the collaborative project, fetched once per session token. */
  function collabInfo(a) {
    if (collab.infoFor !== a.token) {
      collab.infoFor = a.token; collab.info = null;
      API.getProject().then(r => { collab.info = r.project; if (state.page === "home") render(); }).catch(() => {});
    }
    return collab.info;
  }
  async function saveRename(id) {
    const name = $("renameBox").value.trim();
    if (!name) return banner("项目名称不能为空。", "error");
    if (id === "@collab") {
      try { await API.updateProject({ name }); } catch (err) { return collabErr("改名失败", err); }
      if (collab.info) collab.info.name = name;
      if (collab.active && state.project) state.project.name = name;
    } else {
      const target = state.project && state.project.id === id ? state.project : S.list().find(x => x.id === id);
      if (target) { target.name = name; S.save(target); }
    }
    state.renaming = null; render();
  }
  document.addEventListener("keydown", e => {
    if (e.target.id !== "renameBox" || e.isComposing) return;
    if (e.key === "Enter") saveRename(state.renaming);
    if (e.key === "Escape") { state.renaming = null; render(); }
  });
  document.addEventListener("keydown", e => {
    if (e.target.id !== "themeRename" || e.isComposing) return;
    if (e.key === "Enter") {
      const v = e.target.value.trim();
      if (themeState && themeState.renaming && v) {
        const g = themeState.groups.find(x => x.id === themeState.renaming);
        if (g) { g.name = v; saveTheme(); }
      }
      themeState.renaming = null; render();
    }
    if (e.key === "Escape") { themeState.renaming = null; render(); }
  });

  function collabHome() {
    if (!state.backend) return "";
    const a = API.auth();
    if (a) {
      const isA = a.role === "A";
      const code = collab.room && collab.room.active ? collab.room.code : a.roomCode;
      const info = collabInfo(a);
      return '<div class="card"><h2>协作项目 <span class="pill Include">服务器模式</span></h2>' +
        (isA && info ? (state.renaming === "@collab" ? renameForm(info.name, "@collab")
          : '<div class="row tight"><b>' + esc(info.name) + '</b><button class="btn-sm" data-rename="@collab">改名</button></div>' +
            '<p class="muted">创建于 ' + esc(String(info.created_at || "").slice(0, 10)) + ' · 负责人 ' + esc(a.nickname || "未填昵称") + '</p>') : "") +
        '<p class="muted">你以 ' + (isA ? '筛选者 A（负责人）' : '筛选者 B（参与者）') + ' 身份参与「' + esc(state.project && collab.active ? state.project.name : "协作项目") + '」' +
        (a.nickname ? ' · ' + esc(a.nickname) : '') + '。</p>' +
        (isA && collab.members && collab.members.some(m => m.role === "B")
          ? '<div class="hint">同伴已加入：<b>' + esc((collab.members.find(m => m.role === "B") || {}).nickname || "筛选者 B") + '</b> · 各自盲筛，都锁定后揭盲对照。</div>'
          : '') +
        (isA
          ? (code
            ? '<div class="hint">邀请码：<code style="font-size:16px;letter-spacing:2px">' + esc(code) + '</code>　发给同伴，对方在「通过邀请码加入」中填写即可。' +
              '<div class="row tight" style="margin-top:8px"><button class="btn-sm" id="btnRegenCode">重新生成邀请码</button>' +
              '<button class="btn-sm btn-danger" id="btnRevokeCode">撤销邀请码</button></div></div>'
            : (collab.solo
              ? '<div class="hint" style="margin:8px 0">这是单人项目，无需揭盲即可直接生成地图与报告。想要双人核对时，可生成邀请码邀请同伴；一旦同伴加入，项目将重新进入盲态，两人独立筛选后再对照，你已完成的标注会保留。</div>' +
                '<div class="row tight" style="margin-top:8px"><button class="primary" id="btnInvitePartner">邀请同伴一起盲筛（可选）</button></div>'
              : '<div class="banner" style="margin:8px 0">邀请码已撤销，新同伴暂时无法加入（可重新生成）。<div class="row tight" style="margin-top:8px"><button class="btn-sm" id="btnRegenCode">重新生成邀请码</button></div></div>'))
          : '') +
        '<div class="row tight" style="margin-top:10px"><button class="primary" id="btnCollabEnterProject">进入协作项目</button>' +
        '<button class="btn-sm" id="btnCollabLeave">退出协作</button></div></div>';
    }
    return '<details class="card adv"><summary>邀请同伴一起筛（可选）</summary>' +
      '<p class="muted">你创建项目，同伴凭邀请码加入。两人各自判断，完成后再对照。</p>' +
      '<div class="grid-2">' +
      '<div><h3>创建协作项目（我是负责人 / 筛选者 A）</h3>' +
      '<label>项目名称</label><input type="text" id="collabName" placeholder="例如：城市绿地连通性与鸟类多样性" style="width:100%">' +
      '<label style="margin-top:8px">项目说明（可选）</label><input type="text" id="collabDesc" placeholder="一句话说明研究范围" style="width:100%">' +
      '<label style="margin-top:8px">你的昵称（可选）</label><input type="text" id="collabNick" placeholder="Screener A" style="width:100%">' +
      '<div style="margin-top:10px"><button class="primary" id="btnCollabCreate">创建并生成邀请码</button></div></div>' +
      '<div><h3>通过邀请码加入（我是参与者 / 筛选者 B）</h3>' +
      '<label>邀请码（6–8 位数字）</label><input type="text" id="joinCode" placeholder="例如：482913" style="width:100%">' +
      '<label style="margin-top:8px">你的昵称</label><input type="text" id="joinNick" placeholder="例如：Alice" style="width:100%">' +
      '<div style="margin-top:10px"><button class="primary" id="btnCollabJoin">加入协作项目</button></div></div></div>' +
      '<div class="hint">本机已有的单机项目仍保留在下方，可随时打开；直接双击打开 LitMap.html 时仅显示单机模式。</div></details>';
  }
  const LOGO_MARK = '<span class="logo-seal" aria-hidden="true"></span>';
  function heroNext(proj) {
    const n = proj.records.length, a = Object.keys(proj.labels.A).length, b = Object.keys(proj.labels.B).length;
    const rep = C.agreementReport(proj.labels.A, proj.labels.B, proj.records);
    const open = Array.from(new Set(rep.disagreements.concat(rep.unclear))).filter(id => !proj.arbitration[id]).length;
    if (!n) return { page: "import", line: "先放进一批文献" };
    if (isSolo(proj) && a < n) return { page: "screen", line: "读到第 " + a + " 篇，共 " + n + " 篇" };
    if (!isSolo(proj) && (a < n || b < n)) return { page: "screen", line: "A " + a + " / " + n + " · B " + b + " / " + n };
    if (open) return { page: "validate", line: "还有 " + open + " 篇需要决定" };
    return { page: "map", line: "文献已经整理好了" };
  }
  function heroPct(proj) {
    const n = proj.records.length, a = Object.keys(proj.labels.A).length, b = Object.keys(proj.labels.B).length;
    if (!n) return 0;
    return Math.max(0, Math.min(1, isSolo(proj) ? a / n : (a + b) / (2 * n)));
  }
  const ring = (v, text) => '<svg class="ring" viewBox="0 0 120 120" role="img" aria-label="' + text + '"><circle cx="60" cy="60" r="52"/><circle class="val" cx="60" cy="60" r="52" pathLength="100" stroke-dasharray="' + Math.max(0, Math.min(100, v * 100)) + ' 100"/><text x="60" y="68">' + text + '</text></svg>';
  function heroProgressCard(p, last) {
    if (collab.active || !last) return "";
    const proj = p || last, nx = heroNext(proj), pct = heroPct(proj), open = !!p;
    const go = open
      ? '<button class="primary hp-go" data-page="' + nx.page + '">继续采摘 →</button>'
      : '<button class="primary hp-go" data-open="' + esc(proj.id) + '">继续采摘 →</button>';
    return '<div class="hero-progress" id="heroProgress">' +
      '<div class="hp-kicker">' + (open ? "当前项目" : "上次的项目") + '</div>' +
      '<div class="hp-name">' + esc(proj.name) + '</div>' +
      '<div class="hp-row">' + ring(pct, Math.round(pct * 100) + "%") +
      '<div class="hp-info"><div class="hp-count">' + esc(nx.line) + '</div>' + go +
      '</div>' +
      '</div></div>';
  }
  /* Hero deck: 4 张卡，点谁谁到最上层 */
  const HA_CARDS = [
    { key: "nook", label: "插画：绿色扶手椅与书架", cap: "field notes · 阅读角的午后" },
    { key: "flowers", label: "插画：书堆与花", cap: "field notes · 书堆与花" },
    { key: "ladder", label: "插画：图书馆里爬上梯子的女孩", cap: "field notes · 爬上梯子" },
    { key: "shelf", label: "插画：灯下的书架", cap: "field notes · 灯下那一格" }
  ];
  let heroTop = 0;
  function applyHeroSlots() {
    const art = document.getElementById("heroArt");
    if (!art) return;
    const cards = art.querySelectorAll(".ha-card");
    const n = HA_CARDS.length;
    cards.forEach(c => {
      const i = HA_CARDS.findIndex(x => x.key === c.dataset.key);
      if (i >= 0) c.dataset.slot = String((i - heroTop + n) % n);
    });
    const cap = document.getElementById("haCap");
    if (cap) cap.textContent = HA_CARDS[heroTop].cap;
  }
  /* Hero 3D: 指针倾斜视差 + 点击「抽出」卡片 */
  /* ===== 共享元素：图鉴 → 页面头图（FLIP / WAAPI） ===== */
  const PAGE_HERO = {};
  let heroFlip = null;

  function insertPageHero() {
    const a = PAGE_HERO[state.page];
    if (!a) return;
    const box = $("content");
    if (!box || box.querySelector(".page-hero")) return;
    const el = document.createElement("div");
    el.className = "page-hero";
    el.setAttribute("data-no-enter", "");
    el.innerHTML = '<div class="page-hero-art" data-art="' + a[0] + '" aria-hidden="true"></div><span class="page-hero-cap">' + a[1] + '</span>';
    box.insertBefore(el, box.firstChild);
  }

  function flipTo(el, from) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const sx = from.width / r.width, sy = from.height / r.height;
    const dx = from.left - r.left, dy = from.top - r.top;
    el.animate([
      { transformOrigin: "top left", transform: "translate(" + dx + "px," + dy + "px) scale(" + sx + "," + sy + ")" },
      { transformOrigin: "top left", transform: "none" }
    ], { duration: 520, easing: "cubic-bezier(.22,1,.36,1)" });
  }

  function runHeroFlip() {
    const f = heroFlip;
    heroFlip = null;
    if (!f) return;
    if (f.kind === "to" && state.page === f.page) {
      const el = document.querySelector(".page-hero-art");
      if (el) flipTo(el, f.rect);
    } else if (f.kind === "back" && state.page === "home") {
      const g = document.querySelector('.paper-gallery .pg[data-page="' + f.from + '"] .pg-ph');
      if (g) flipTo(g, f.rect);
    }
  }

  /* ===== 滚动叙事：图鉴四格进视口逐张出现 ===== */
  function bindReveal() {
    if (!("IntersectionObserver" in window)) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const els = Array.from(document.querySelectorAll("#content .paper-gallery .pg"));
    if (!els.length) return;
    els.forEach((el, i) => { el.classList.add("rv"); el.style.transitionDelay = (i * 70) + "ms"; });
    const io = new IntersectionObserver(entries => {
      entries.forEach(en => { if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); } });
    }, { threshold: .12 });
    els.forEach(el => io.observe(el));
  }

  function bindHeroArt3D() {
    const art = document.getElementById("heroArt");
    if (!art) return;
    let raf = 0, tx = 0, ty = 0;
    art.addEventListener("pointermove", e => {
      const r = art.getBoundingClientRect();
      tx = Math.max(-1, Math.min(1, ((e.clientX - r.left) / Math.max(1, r.width) - .5) * 2));
      ty = Math.max(-1, Math.min(1, ((e.clientY - r.top) / Math.max(1, r.height) - .5) * 2));
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        art.style.setProperty("--tx", tx.toFixed(3));
        art.style.setProperty("--ty", ty.toFixed(3));
      });
    });
    art.addEventListener("pointerleave", () => { art.style.setProperty("--tx", "0"); art.style.setProperty("--ty", "0"); });
    let drag = null, suppressClick = false;
    art.addEventListener("pointerdown", e => {
      if (e.button !== 0 || e.target.closest("button, a")) return;
      const card = e.target.closest(".ha-card");
      if (!card || card.dataset.slot !== "0") return;
      drag = { card: card, x0: e.clientX, y0: e.clientY, dx: 0, dy: 0, moved: false, id: e.pointerId };
      try { art.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    art.addEventListener("pointermove", e => {
      if (!drag || e.pointerId !== drag.id) return;
      drag.dx = e.clientX - drag.x0; drag.dy = e.clientY - drag.y0;
      if (!drag.moved && Math.hypot(drag.dx, drag.dy) > 8) { drag.moved = true; drag.card.style.transition = "none"; }
      if (!drag.moved) return;
      drag.card.style.translate = drag.dx + "px " + (drag.dy * .25) + "px";
      drag.card.style.rotate = Math.max(-14, Math.min(14, drag.dx * .03)) + "deg";
      drag.card.style.opacity = String(Math.max(.15, 1 - Math.abs(drag.dx) / 380));
    });
    const endDrag = e => {
      if (!drag) return;
      const d = drag; drag = null;
      if (!d.moved) return;
      suppressClick = true; setTimeout(() => { suppressClick = false; }, 80);
      const dx = d.dx;
      const clear = () => { d.card.style.transition = ""; d.card.style.translate = ""; d.card.style.rotate = ""; d.card.style.opacity = ""; };
      if (Math.abs(dx) >= 70) {
        const dir = dx > 0 ? 1 : -1;
        const next = (heroTop + dir + HA_CARDS.length) % HA_CARDS.length;
        // 不飞出消失：清掉拖拽内联样式 → 切换 slot，让 CSS spring 过渡把它收回牌堆后层
        clear();
        heroTop = next; applyHeroSlots();
      } else {
        const a = d.card.animate([
          { translate: dx + "px " + (d.dy * .25) + "px", rotate: Math.max(-14, Math.min(14, dx * .03)) + "deg" },
          { translate: "0px 0px", rotate: "0deg" }
        ], { duration: 380, easing: "cubic-bezier(.34,1.3,.5,1)" });
        let doneB = false;
        const fireB = () => { if (doneB) return; doneB = true; clear(); };
        if (a && a.finished) a.finished.then(fireB, fireB);
        setTimeout(fireB, 420);
      }
    };
    art.addEventListener("pointerup", endDrag);
    art.addEventListener("pointercancel", endDrag);
    art.addEventListener("click", e => {
      if (suppressClick) return;
      if (e.target.closest("button, a")) return;
      const card = e.target.closest(".ha-card");
      if (!card) return;
      const i = HA_CARDS.findIndex(x => x.key === card.dataset.key);
      if (i >= 0 && i !== heroTop) { heroTop = i; applyHeroSlots(); }
    });
    art.addEventListener("keydown", e => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const card = e.target.closest(".ha-card");
      if (!card) return;
      e.preventDefault();
      const i = HA_CARDS.findIndex(x => x.key === card.dataset.key);
      if (i >= 0 && i !== heroTop) { heroTop = i; applyHeroSlots(); }
    });
  }
  function viewHome() {
    const list = window.LitFX.sort(S.list());
    const p = state.project;
    const rows = list.map(x =>
      '<div class="project-item" data-flip="p-' + esc(x.id) + '" data-id="' + esc(x.id) + '" data-n="' + x.records.length + '" data-done="' + Object.keys(x.labels.A).length + '" data-titles="' + esc(JSON.stringify(x.records.slice(0, 2).map(r => r.title))) + '">' +
      '<button type="button" class="grip" aria-label="拖动排序（或用上下方向键）">⠿</button><div>' + (state.renaming === x.id ? renameForm(x.name, x.id) : '<div class="name">' + esc(x.name) + '</div>') +
      '<div class="muted">' + x.records.length + ' 条记录 · ' + esc(x.coderName && x.coderName.A && x.coderName.A !== "Coder A" ? x.coderName.A : "本机项目") + ' · 创建于 ' + esc(String(x.createdAt || "").slice(0, 10)) + ' · 更新于 ' + esc((x.updatedAt || "").slice(0, 16).replace("T", " ")) + '</div></div>' +
      '<div class="row tight"><button class="primary btn-sm" data-open="' + esc(x.id) + '">进入 →</button>' +
      '<button class="btn-sm" data-rename="' + esc(x.id) + '">改名</button>' +
      '<button class="btn-sm btn-danger" data-del="' + esc(x.id) + '">删除</button></div></div>'
    ).join("");
    const projects = '<div class="card scrap-projects"><h2>已有项目</h2>' + (list.length > 1 ? window.LitFX.sortBar() : "") + (rows || '<div class="empty"><b>还没有项目</b><br>先在下方填写名称，点「新建项目」。</div>') + '</div>';
    const last = p || list[0];
    const stage = '<section class="hero-stage" id="heroStage">' +
      '<div class="hero-copy"><span class="hero-kicker">' + LOGO_MARK + 'LitMap · 文献综述林地</span>' +
      '<h1 class="hero-title"><span class="ht-line"><span class="ht-in">穿过文献林地，</span></span><br><span class="ht-line"><span class="ht-in">把沿途拾起的</span><em class="ht-in">绘成地图</em></span></h1>' +
      '<p class="hero-en">Forage through the noise. Map what matters.</p>' +
      heroProgressCard(p, last) + '</div>' +
      '<div class="hero-art" id="heroArt">' +
      '<span class="scrap-tape scrap-tape-hero" aria-hidden="true"></span>' +
      '<div class="ha-deck">' +
      HA_CARDS.map((c, i) => '<div class="ha-card ha-' + c.key + '" data-key="' + c.key + '" data-slot="' + ((i - heroTop + HA_CARDS.length) % HA_CARDS.length) + '" role="img" tabindex="0" aria-label="' + c.label + '"></div>').join('') +
      '</div>' +
      '<span class="ha-spark" aria-hidden="true">✦</span>' +
      '<span class="ha-cap" id="haCap">' + HA_CARDS[heroTop].cap + '</span>' +
      '</div>' +
      '<div class="hero-marquee" aria-hidden="true"><span>FORAGE THROUGH THE NOISE ✦ MAP WHAT MATTERS ✦ 穿过文献林地 ✦ 把沿途拾起的绘成地图 ✦ </span><span>FORAGE THROUGH THE NOISE ✦ MAP WHAT MATTERS ✦ 穿过文献林地 ✦ 把沿途拾起的绘成地图 ✦ </span></div>' +
      '</section>';
    const gallery = '<div class="gal-hint">四步走完一次综述 · 点任意一格进入</div>' +
      '<div class="paper-gallery">' +
      '<button type="button" class="pg pg-1" data-page="query" aria-label="01 检索策略：灯下那一格，进入检索策略"><span class="pg-ph" role="img" aria-label="插画：灯下的书架"></span><span class="pg-cap"><b>01</b> 检索策略 —— 灯下那一格 <i>→</i></span></button>' +
      '<button type="button" class="pg pg-2" data-page="import" aria-label="02 文献池：LIBRERIA，进入导入文献池"><span class="pg-ph" role="img" aria-label="插画：LIBRERIA 书店"></span><span class="pg-cap"><b>02</b> 文献池 —— LIBRERIA <i>→</i></span></button>' +
      '<button type="button" class="pg pg-3" data-page="screen" aria-label="03 筛选：爬上梯子，进入文献筛选"><span class="pg-ph" role="img" aria-label="插画：图书馆里爬上梯子的女孩"></span><span class="pg-cap"><b>03</b> 筛选 —— 爬上梯子 <i>→</i></span></button>' +
      '<button type="button" class="pg pg-4" data-page="map" aria-label="04 文献地图：书脊上的街道，进入文献地图"><span class="pg-ph" role="img" aria-label="插画：书脊上的作家街道"></span><span class="pg-cap"><b>04</b> 文献地图 —— 书脊上的街道 <i>→</i></span></button>' +
      '</div>';
    return stage + gallery + projects + '<div class="card create"><h2>新建项目</h2><p class="muted">' +
      (state.backend && !API.auth()
        ? '新建一个单人综述项目，数据保存在服务器；创建后可凭邀请码邀请同伴一起盲筛（可选）。'
        : '给这次综述起个名字，通常就是你想弄清楚的问题。数据只保存在这个浏览器里。') + '</p>' +
      '<div class="row tight"><input type="text" id="newName" placeholder="例如：城市绿地连通性与鸟类多样性" style="min-width:280px">' +
      '<button id="btnNew">新建项目</button></div></div>' + collabHome();
  }

  /* Plain-language Kappa bands (Landis & Koch, 1977). */
  function kappaHero(rep, p) {
    const k = rep.kappa3;
    if (Number.isNaN(k)) return "";
    const word = k < 0 ? "低于偶然水平" : k <= .2 ? "轻微一致" : k <= .4 ? "一般一致" : k <= .6 ? "中等一致" : k <= .8 ? "较强一致" : "几乎完全一致";
    const ids = Array.from(new Set(rep.disagreements.concat(rep.unclear))), left = ids.filter(id => !p.arbitration[id]).length;
    const map = left ? "" : '<div class="card hero"><div><span class="muted">筛选与仲裁已完成</span><h1>证据地图已就绪</h1><button class="primary" data-page="map">查看文献地图 →</button></div></div>';
    return map + '<div class="card hero compact"><div><span class="muted">两位筛选者的一致程度</span><h1>' + word + '</h1><p class="muted">' +
      (left ? "还有 " + left + " 篇等待仲裁" : "全部分歧已解决") + '</p>' +
      '</div>' + ring(k, k.toFixed(2)) + '</div>';
  }

  /* ---------- 首页 Hero：2.5D 微缩林地（纯 Canvas 2D；拖动惯性 / 视差 / 翻转成网络） ---------- */
  let woodRaf = 0;
  let heroMapOpen = false;
  let woodTheta = 0.35;
  let woodTilt = 0;
  let woodVel = 0;
  const woodPar = { x: 0, y: 0 };
  const woodParT = { x: 0, y: 0 };
  const WOOD_SKIN = { pink: "#F42C6D", olive: "#A3B14E", light: "#0095B6" };
  function woodAccent() {
    const skin = document.documentElement.dataset.skin || "pink";
    return WOOD_SKIN[skin] || WOOD_SKIN.pink;
  }
  function woodHexA(hex, a) {
    const h = String(hex || "").replace("#", "");
    const s = h.length === 3 ? h.split("").map(c => c + c).join("") : h;
    const n = parseInt(s, 16) || 0;
    return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  }
  function woodRoundRect(c, x, y, w, h, r) {
    c.beginPath();
    c.moveTo(x + r, y);
    c.arcTo(x + w, y, x + w, y + h, r);
    c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r);
    c.arcTo(x, y, x + w, y, r);
    c.closePath();
  }
  function mountWoodland() {
    const cv = document.getElementById("woodlandCanvas");
    if (!cv) return;
    if (woodRaf) { cancelAnimationFrame(woodRaf); woodRaf = 0; }
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    const rect = cv.getBoundingClientRect();
    const W = Math.max(240, Math.round(rect.width || 420));
    const H = Math.max(180, Math.round(rect.height || 240));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const proj = state.project || S.list()[0];
    const pct = proj ? heroPct(proj) : 0;

    const cx = W * 0.5, cy = H * 0.44;
    const RX = Math.min(W * 0.36, 176), RY0 = RX * 0.46, HZ0 = RX * 0.36;

    let seed = 20261227;
    const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };

    const PATH_N = 28, path = [];
    for (let i = 0; i <= PATH_N; i++) {
      const t = i / PATH_N;
      const u = (1 - t) * (1 - t) * 0.1 + 2 * (1 - t) * t * 0.5 + t * t * 0.9;
      const v = (1 - t) * (1 - t) * 0.88 + 2 * (1 - t) * t * 0.5 + t * t * 0.12;
      path.push([u, v]);
    }

    const FRUIT_N = Math.max(6, Math.min(16, proj ? proj.records.length : 12));
    const fruits = [];
    for (let i = 0; i < FRUIT_N; i++) {
      const u = 0.08 + rnd() * 0.84, v = 0.08 + rnd() * 0.84;
      let best = 1, bestD = 9;
      path.forEach(([pu, pv], j) => { const d = (pu - u) * (pu - u) + (pv - v) * (pv - v); if (d < bestD) { bestD = d; best = j / PATH_N; } });
      fruits.push({ u: u, v: v, t: best, r: 2.6 + rnd() * 2.2, ph: rnd() * 6.283 });
    }
    fruits.sort((a, b) => a.t - b.t);
    const collected = Math.min(fruits.length, Math.round(pct * fruits.length));
    const netCx = cx, netCy = cy + H * 0.06;
    const net = fruits.map((f, i) => {
      const ang = (i / fruits.length) * 6.283 - 1.5708;
      const rad = Math.min(W, H * 1.7) * (0.24 + (i % 3) * 0.06);
      return [netCx + Math.cos(ang) * rad * 1.28, netCy + Math.sin(ang) * rad * 0.6];
    });
    const edges = [];
    for (let i = 0; i < fruits.length; i++) {
      edges.push([i, (i + 1) % fruits.length]);
      if (i % 3 === 0) edges.push([i, (i + 5) % fruits.length]);
    }

    const bushes = [];
    for (let i = 0; i < 16 && bushes.length < 7; i++) {
      const u = 0.08 + rnd() * 0.84, v = 0.08 + rnd() * 0.84;
      let near = 9; path.forEach(([pu, pv]) => { const d = Math.hypot(pu - u, pv - v); if (d < near) near = d; });
      if (near < 0.11) continue;
      bushes.push({ u: u, v: v, s: 0.7 + rnd() * 0.8 });
    }

    // 地表纹理：散点 / 草簇 / 石块
    const specks = [];
    for (let i = 0; i < 42; i++) specks.push({ u: rnd(), v: rnd(), r: 0.5 + rnd() * 1.1, a: 0.05 + rnd() * 0.13 });
    const tufts = [];
    for (let i = 0; i < 12; i++) tufts.push({ u: 0.08 + rnd() * 0.84, v: 0.08 + rnd() * 0.84, s: 0.7 + rnd() * 0.6 });
    const stones = [];
    for (let i = 0; i < 6; i++) stones.push({ u: 0.1 + rnd() * 0.8, v: 0.1 + rnd() * 0.8, r: 1.4 + rnd() * 1.8 });
    const motes = [];
    for (let i = 0; i < 18; i++) motes.push({ x: rnd(), y: rnd(), z: rnd(), ph: rnd() * 6.283 });

    const reduce = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

    function pr(u, v, h) {
      const x = u - 0.5, z = v - 0.5;
      const c = Math.cos(woodTheta), s = Math.sin(woodTheta);
      const xr = x * c - z * s, zr = x * s + z * c;
      const ry = RY0 * (1 + woodTilt * 0.22);
      const hz = HZ0 * (1 + Math.abs(woodTilt) * 0.1);
      return [cx + (xr - zr) * RX, cy + (xr + zr) * ry - (h || 0) * hz, xr + zr];
    }

    let expand = heroMapOpen ? 1 : 0;
    let expandTarget = expand, expandT0 = 0, expandFrom = expand;
    let dragging = false, dragX = 0, lastT = 0, lastMoveT = 0;

    function draw(now) {
      const accent = woodAccent();
      const ease = expand * expand * (3 - 2 * expand);
      const rt = RY0 * (1 + woodTilt * 0.22);
      const flipSk = Math.cos(ease * Math.PI / 2);     // 1 → 0：岛体横向翻转收拢
      const islandA = 1 - ease;                         // 展开时岛体淡出
      ctx.clearRect(0, 0, W, H);

      if (islandA > 0.02) {
        ctx.save();
        ctx.globalAlpha = islandA;
        ctx.translate(cx, 0); ctx.scale(Math.max(0.02, flipSk), 1); ctx.translate(-cx, 0);

        // 岛下阴影
        const sy = cy + rt * 2 + 18;
        const sg = ctx.createRadialGradient(cx, sy, 4, cx, sy, RX * 1.1);
        sg.addColorStop(0, "rgba(0,0,0,.42)"); sg.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = sg; ctx.beginPath(); ctx.ellipse(cx, sy, RX * 1.1, rt * 0.66, 0, 0, 6.283); ctx.fill();

        // 小岛（旋转菱形 + 厚度）
        const A = pr(0, 0, 0), B = pr(1, 0, 0), Cc = pr(1, 1, 0), D = pr(0, 1, 0);
        const th = 15;
        const poly = [A, B, Cc, D];
        ctx.fillStyle = "#15121b";
        ctx.beginPath();
        poly.forEach((q, i) => { if (i === 0) ctx.moveTo(q[0], q[1] + th); else ctx.lineTo(q[0], q[1] + th); });
        ctx.closePath(); ctx.fill();
        const tg = ctx.createLinearGradient(cx, cy - rt, cx, cy + rt * 2);
        tg.addColorStop(0, "#2b2736"); tg.addColorStop(1, "#1c1926");
        ctx.fillStyle = tg;
        ctx.beginPath();
        poly.forEach((q, i) => { if (i === 0) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]); });
        ctx.closePath(); ctx.fill();
        ctx.strokeStyle = woodHexA(accent, 0.35); ctx.lineWidth = 1;
        ctx.beginPath();
        poly.forEach((q, i) => { if (i === 0) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]); });
        ctx.closePath(); ctx.stroke();

        // 小径
        ctx.save();
        ctx.lineCap = "round"; ctx.lineJoin = "round";
        ctx.strokeStyle = "rgba(255,255,255,.09)"; ctx.lineWidth = 7;
        ctx.beginPath();
        path.forEach(([u, v], i) => { const q = pr(u, v, 0); if (i === 0) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]); });
        ctx.stroke();
        ctx.strokeStyle = woodHexA(accent, 0.4); ctx.lineWidth = 1.4; ctx.setLineDash([3, 6]);
        ctx.beginPath();
        path.forEach(([u, v], i) => { const q = pr(u, v, 0); if (i === 0) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]); });
        ctx.stroke();
        ctx.restore();

        // 地表散点 / 草簇 / 石块
        specks.forEach(sp => { const q = pr(sp.u, sp.v, 0.005); ctx.fillStyle = "rgba(255,255,255," + sp.a + ")"; ctx.beginPath(); ctx.arc(q[0], q[1], sp.r, 0, 6.283); ctx.fill(); });
        tufts.forEach(tf => {
          const q = pr(tf.u, tf.v, 0); const sf = tf.s * (RX / 170);
          ctx.strokeStyle = "rgba(126,152,112,.55)"; ctx.lineWidth = 1;
          for (let k = -1; k <= 1; k++) { ctx.beginPath(); ctx.moveTo(q[0], q[1]); ctx.lineTo(q[0] + k * 3.6 * sf, q[1] - (7 - Math.abs(k) * 2) * sf); ctx.stroke(); }
        });
        stones.forEach(st => { const q = pr(st.u, st.v, 0.01); ctx.fillStyle = "rgba(168,160,180,.32)"; ctx.beginPath(); ctx.ellipse(q[0], q[1], st.r, st.r * 0.6, 0, 0, 6.283); ctx.fill(); });

        // 灌木 + 小人（按深度排序）
        const ip = [];
        bushes.forEach(b => { const q = pr(b.u, b.v, 0.02); ip.push({ d: q[2], k: "bush", q: q, b: b }); });
        const pi = Math.max(0, Math.min(PATH_N, Math.round(pct * PATH_N)));
        const q0 = path[pi]; const pq = pr(q0[0], q0[1], 0.03);
        ip.push({ d: pq[2], k: "person", q: pq });
        ip.sort((a, b) => a.d - b.d);
        ip.forEach(it => {
          if (it.k === "bush") {
            const b = it.b, q = it.q, bx = q[0], by = q[1]; const s = b.s * (RX / 170);
            ctx.strokeStyle = "#3a3340"; ctx.lineWidth = 1.4;
            ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(bx, by - 9 * s); ctx.stroke();
            const cols = ["#232a22", "#2c3529", "#364334"];
            for (let k = 0; k < 3; k++) {
              const w = (13 - k * 3) * s, hh = (10 - k * 2) * s, yy = by - (13 + k * 8) * s;
              ctx.fillStyle = cols[k];
              ctx.beginPath(); ctx.moveTo(bx, yy - hh); ctx.lineTo(bx + w, yy); ctx.lineTo(bx, yy + hh * 0.7); ctx.lineTo(bx - w, yy); ctx.closePath(); ctx.fill();
              ctx.strokeStyle = "rgba(255,255,255,.07)"; ctx.lineWidth = 1;
              ctx.beginPath(); ctx.moveTo(bx - w * 0.8, yy); ctx.lineTo(bx + w * 0.25, yy - hh * 0.8); ctx.stroke();
            }
            return;
          }
          const px = it.q[0], py = it.q[1];
          const bob = reduce ? 0 : Math.sin(now / 520) * 1.1;
          ctx.fillStyle = "rgba(0,0,0,.42)"; ctx.beginPath(); ctx.ellipse(px, py + 2, 9, 3.4, 0, 0, 6.283); ctx.fill();
          ctx.fillStyle = "#2b2833";
          ctx.beginPath(); ctx.moveTo(px - 5.5, py); ctx.lineTo(px + 5.5, py); ctx.lineTo(px + 3.6, py - 16 + bob); ctx.lineTo(px - 3.6, py - 16 + bob); ctx.closePath(); ctx.fill();
          ctx.fillStyle = accent; ctx.fillRect(px - 4, py - 15 + bob, 8, 2.4);
          ctx.fillStyle = "#f0e9e2"; ctx.beginPath(); ctx.arc(px, py - 20 + bob, 4, 0, 6.283); ctx.fill();
          ctx.fillStyle = "#2b2833"; ctx.beginPath(); ctx.arc(px, py - 21.5 + bob, 4.4, Math.PI, 6.283); ctx.fill();
          const lx = px + 10, ly = py - 9 + bob * 0.6;
          const lg = ctx.createRadialGradient(lx, ly, 0, lx, ly, 15);
          lg.addColorStop(0, woodHexA(accent, 0.95)); lg.addColorStop(0.35, woodHexA(accent, 0.4)); lg.addColorStop(1, woodHexA(accent, 0));
          ctx.fillStyle = lg; ctx.beginPath(); ctx.arc(lx, ly, 15, 0, 6.283); ctx.fill();
          ctx.fillStyle = "#fff6e0"; ctx.beginPath(); ctx.arc(lx, ly, 2, 0, 6.283); ctx.fill();
          ctx.strokeStyle = "rgba(255,255,255,.5)"; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(px + 4, py - 11 + bob); ctx.lineTo(lx - 1, ly - 2); ctx.stroke();
        });

        // 口袋徽标
        const label = "口袋 ×" + collected;
        ctx.font = "600 11px -apple-system,'PingFang SC',sans-serif";
        const tw = ctx.measureText(label).width;
        const ppx = pq[0], ppy = pq[1];
        const bxx = Math.max(6, Math.min(W - tw - 25, ppx + 14));
        const byy = Math.max(8, ppy - 50);
        ctx.fillStyle = "rgba(17,17,20,.75)";
        woodRoundRect(ctx, bxx, byy, tw + 16, 21, 10); ctx.fill();
        ctx.strokeStyle = woodHexA(accent, 0.55); ctx.lineWidth = 1; woodRoundRect(ctx, bxx, byy, tw + 16, 21, 10); ctx.stroke();
        ctx.fillStyle = "#f3eff2"; ctx.textBaseline = "middle";
        ctx.fillText(label, bxx + 8, byy + 11.5);
        ctx.restore();
      }

      // 果实屏幕位置（岛上 → 向外散开 + 网络缓慢自转）
      const nspin = (now || 0) * 0.00012;
      const ns = Math.sin(nspin), nc = Math.cos(nspin);
      const fpos = fruits.map((f, i) => {
        const a = pr(f.u, f.v, 0.03), b = net[i];
        const bx = netCx + (b[0] - netCx) * nc - (b[1] - netCy) * ns;
        const by = netCy + (b[0] - netCx) * ns + (b[1] - netCy) * nc;
        return [a[0] + (bx - a[0]) * ease, a[1] + (by - a[1]) * ease, a[2]];
      });

      // 网络连线（展开后，流动辉光）
      if (ease > 0.02) {
        ctx.save(); ctx.globalAlpha = Math.min(1, ease) * 0.85; ctx.strokeStyle = accent; ctx.lineWidth = 1.4;
        ctx.shadowColor = accent; ctx.shadowBlur = 9;
        ctx.setLineDash([5, 7]); ctx.lineDashOffset = -(now / 55) % 12;
        edges.forEach(([i, j]) => { if (i >= fpos.length || j >= fpos.length) return; ctx.beginPath(); ctx.moveTo(fpos[i][0], fpos[i][1]); ctx.lineTo(fpos[j][0], fpos[j][1]); ctx.stroke(); });
        ctx.restore();
      }

      // 萤火微粒（环境飘浮）
      motes.forEach(m => {
        const mx = cx + (m.x - 0.5) * W * 1.05 + Math.sin(now / 2400 + m.ph) * 14;
        const my = cy - 16 + (m.y - 0.5) * H * 0.78 + Math.cos(now / 3000 + m.ph) * 8 - m.z * 36;
        const ma = 0.12 + 0.5 * Math.abs(Math.sin(now / 1500 + m.ph));
        ctx.fillStyle = woodHexA(accent, ma * 0.75);
        ctx.beginPath(); ctx.arc(mx, my, 1 + m.z * 1.4, 0, 6.283); ctx.fill();
      });

      // 发光果实（最上层）
      fruits.forEach((f, i) => {
        const x = fpos[i][0], y = fpos[i][1];
        const isCol = i < collected;
        const pulse = 0.78 + 0.22 * Math.sin(now / 700 + f.ph);
        const alpha = ease > 0.2 ? 1 : (isCol ? 0.2 : 1);
        const r = f.r * (ease > 0.2 ? 1 : pulse) * (0.75 + 0.35 * ease);
        const g = ctx.createRadialGradient(x, y, 0, x, y, r * 5);
        g.addColorStop(0, woodHexA(accent, 0.85 * alpha)); g.addColorStop(0.35, woodHexA(accent, 0.32 * alpha)); g.addColorStop(1, woodHexA(accent, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r * 5, 0, 6.283); ctx.fill();
        ctx.fillStyle = "rgba(255,255,255," + (0.85 * alpha) + ")";
        ctx.beginPath(); ctx.arc(x, y, Math.max(0.8, r * 0.55), 0, 6.283); ctx.fill();
      });
    }

    // pointer：拖动（带惯性甩动）+ 竖直倾斜 + 指针视差
    cv.style.cursor = "grab";
    cv.addEventListener("pointerdown", e => {
      dragging = true; dragX = e.clientX; lastMoveT = performance.now(); woodVel = 0; cv.style.cursor = "grabbing";
      try { cv.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    cv.addEventListener("pointermove", e => {
      if (dragging) {
        const nowp = performance.now();
        const dx = e.clientX - dragX; dragX = e.clientX;
        const dth = dx * 0.012;
        woodTheta += dth;
        const dtm = Math.max(8, nowp - lastMoveT); lastMoveT = nowp;
        woodVel = Math.max(-0.02, Math.min(0.02, dth / dtm));
        if (reduce) draw(nowp);
      }
      const r = cv.getBoundingClientRect();
      woodTilt += ((((e.clientY - r.top) / Math.max(1, r.height)) - 0.5) * 1.5 - woodTilt) * 0.22;
    });
    const endDrag = () => { dragging = false; cv.style.cursor = "grab"; };
    cv.addEventListener("pointerup", endDrag);
    cv.addEventListener("pointercancel", endDrag);
    cv.addEventListener("dblclick", () => { woodTheta += Math.PI; });

    // 视差：指针在 hero 内移动时，小岛 / 文案 / 卡片轻微错位
    const stage = document.getElementById("heroStage");
    if (stage) {
      stage.addEventListener("pointermove", e => {
        const r = stage.getBoundingClientRect();
        woodParT.x = ((e.clientX - r.left) / Math.max(1, r.width) - 0.5) * 2;
        woodParT.y = ((e.clientY - r.top) / Math.max(1, r.height) - 0.5) * 2;
      });
      stage.addEventListener("pointerleave", () => { woodParT.x = 0; woodParT.y = 0; });
    }

    function frame(now) {
      if (!cv.isConnected) { woodRaf = 0; return; }
      const dt = Math.min(48, (now || 0) - (lastT || now || 0));
      lastT = now || 0;
      if (!dragging && !reduce) {
        woodTheta += dt * 0.00022 + woodVel * dt;
        woodVel *= Math.pow(0.9, dt / 16);
        if (Math.abs(woodVel) < 0.0003) woodVel = 0;
      }
      woodPar.x += (woodParT.x - woodPar.x) * 0.085;
      woodPar.y += (woodParT.y - woodPar.y) * 0.085;
      if (stage) {
        stage.style.setProperty("--parx", woodPar.x.toFixed(3));
        stage.style.setProperty("--pary", woodPar.y.toFixed(3));
      }
      cv.style.transform = "translate(" + (woodPar.x * 10).toFixed(1) + "px," + (woodPar.y * 6).toFixed(1) + "px)";
      const target = heroMapOpen ? 1 : 0;
      if (target !== expandTarget) { expandTarget = target; expandFrom = expand; expandT0 = now || 0; }
      const k = Math.min(1, Math.max(0, ((now || 0) - expandT0) / 650));
      const ek = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      expand = expandFrom + (expandTarget - expandFrom) * ek;
      draw(now || 0);
      woodRaf = requestAnimationFrame(frame);
    }

    if (reduce) { draw(0); woodRaf = 0; }
    else { woodRaf = requestAnimationFrame(frame); }
  }

  let woodResizeT = 0;
  window.addEventListener("resize", () => {
    if (state.page !== "home") return;
    clearTimeout(woodResizeT); woodResizeT = setTimeout(mountWoodland, 160);
  });
  document.addEventListener("litmap-theme", () => { if (state.page === "home") mountWoodland(); });

  /* ---------- 1. query assistant ---------- */
  /* Phase 2B-1: server-hosted model (zero-config) with the same offline template as fallback.
     Only reachable when a backend session is active; the file:// path uses viewQueryLocal(). */
  function offlineQuery(question, reason) {
    const base = C.generateTsOffline(question);
    const check = C.checkTsSyntax(base.ts);
    return {
      question: question, source: "offline", fallbackReason: reason || "",
      concepts: base.concepts, synonyms: base.synonyms, ts: base.ts, tsCheck: check, note: base.note,
      verification: { ok: check.ok, syntax: check, grounding: { ok: true, issues: [] }, structure: { ok: true, issues: [] }, attempts: 0, corrected: false },
      trace: []
    };
  }
  function viewQueryBackend() {
    const p = state.project || {};
    const q = p.query || {};
    const st = state.strategyStatus || {};
    const ts = q.ts || "";
    const check = q.tsCheck || (ts ? C.checkTsSyntax(ts) : null);
    const preset = state.ecoPreset;
    const eco = !!state.ecoOn;
    const samples = SAMPLE_TOPICS.slice();
    if (preset && preset.sample_question) samples.push(preset.sample_question);
    state._sampleList = samples;
    const srcPill = q.source === "llm"
      ? '<span class="pill Include">大模型（已校验）</span>'
      : '<span class="pill none">离线模板</span>';
    const ver = q.verification || {};
    const quality = q.quality || null;
    const statusPill = st.enabled
      ? '<span class="pill Include">服务器模型 · ' + esc(st.provider_label || st.provider || "") + ' · ' + esc(st.model || "") + '</span>'
      : '<span class="pill none">服务器未配置 Key · 离线模板</span>';
    return '<div class="card"><h2>把研究问题拆成检索式</h2>' +
      '<p class="muted">默认使用服务器托管的模型，无需填写 API Key。仅发送研究问题（开启预设时附带生态学词表），不发送任何文献记录。模型输出严格 JSON，由后端确定性校验语法与词语依据，未通过时自动自纠一次；额度用尽或模型不可用时回退离线模板。</p>' +
      '<label>研究问题</label><textarea id="qQuestion" placeholder="例如：城市绿地连通性如何影响鸟类多样性？">' + esc(q.question || "") + '</textarea>' +
      '<div class="muted" style="margin-top:8px">示例问题（点击填入）：</div>' +
      '<div class="chips">' + samples.map((t, i) => '<button type="button" class="chip" data-sample="' + i + '">' + esc(t) + '</button>').join("") + '</div>' +
      '<label style="display:flex;align-items:center;gap:8px;margin-top:12px;font-weight:600"><input type="checkbox" id="qEco"' + (eco ? " checked" : "") + ' style="width:auto"> 启用生态学预设包（可选，默认关闭）</label>' +
      '<div class="hint">开启后附加生态学<b>检索草稿</b>：候选词表（物种 / 生境 / 连通性 / 尺度 / 方法 / 结局-暴露）、TS= 模板和鸟类连通性示例问题。词条均为 <b>editorial_suggestion</b> 候选词，<b>不是经系统化词表验证的受控词表</b>；请用已知文献与 WoS 命中数人工复核。仅建议生态学项目开启。</div>' +
      (eco && preset ? '<label style="display:flex;align-items:center;gap:8px;margin-top:8px;font-weight:600"><input type="checkbox" id="qEcoWC"' + (state.ecoWC ? " checked" : "") + ' style="width:auto"> 同时加入 WoS 学科范围限制 <code>WC=</code>（可选，默认关闭）</label>' +
        '<div class="hint">WC= 是 Clarivate 的学科分类字段，属于<b>范围限制</b>（不是主题词）；默认不加入。可用同一问题的「宽泛 TS=」与「TS= AND WC=」对比 WoS 命中数。拟用：<code>' + esc(preset.wc_limit || "") + '</code></div>' +
        '<div class="hint">预设版本 ' + esc(preset.version || "") + ' · 最后复核 ' + esc(preset.last_reviewed || "") + ' · ' + esc(String((preset.terms || []).length)) + ' 个候选词（editorial_suggestion）</div>' : "") +
      '<div class="row tight" style="margin-top:12px"><button class="primary" id="btnGen">' + (ts ? "查看已保存结果" : "生成 TS 检索式") + '</button>' +
      '<button id="btnGenOffline">用离线模板生成</button>' + statusPill + '</div>' +
      (st.enabled ? '<div class="hint">今日团队额度：已用 ' + esc(String(st.calls_today)) + ' / ' + esc(String(st.daily_call_cap)) + ' 次，剩余 $' + esc(Number(st.spend_remaining_usd || 0).toFixed(4)) + '。Key 仅保存在服务器，页面与导出文件均不包含 Key。</div>' : "") +
      '</div>' +
      (ts ? '<div class="card"><h2>生成结果 ' + srcPill + (q.source === "llm" ? AI_PILL : "") + '</h2>' +
        '<h3>核心概念</h3><p>' + (q.concepts || []).map((c, i) => {
          const syn = (q.synonyms && q.synonyms[i]) || [];
          return '<div><code>' + esc(c) + '</code>' + (syn.length > 1 ? ' <span class="muted">（' + esc(syn.join(", ")) + '）</span>' : '') + '</div>';
        }).join("") + '</p>' +
        '<h3>可直接复制的 WoS TS 检索式</h3><pre id="tsOut">' + esc(ts) + '</pre>' +
        (q.wcLimit ? '<h3>WoS 学科范围限制（WC=，可选）</h3><pre id="wcOut">' + esc(q.wcLimit) + '</pre>' +
          '<div class="hint">WC= 是学科分类字段，属于<b>范围限制</b>，不是主题词。</div>' +
          '<h3>限制版检索式（TS= AND WC=）</h3><pre id="combinedOut">' + esc(q.combinedQuery || ts) + '</pre>' +
          '<div class="hint">对照上面的宽泛版（只用 TS=）与限制版，比较 WoS 命中数。</div>'
          : (q.preset === "ecology" ? '<div class="hint">当前是<b>宽泛检索式</b>（只用 TS=，未加 WC= 范围限制）。</div>' : '')) +
        '<div class="row tight"><button id="btnCopyTs">复制检索式</button>' +
        (q.wcLimit ? '<button id="btnCopyCombined">复制合并检索式</button>' : '') +
        (check ? '<span class="pill ' + (check.ok ? "Include" : "Exclude") + '">' + (check.ok ? "语法检查通过" : "语法提示") + '</span>' : "") + '</div>' +
        (check && check.issues.length ? '<ul class="muted">' + check.issues.map(i => '<li>' + esc(i) + '</li>').join("") + '</ul>' : "") +
        (q.query_metadata ? '<details class="adv"><summary>检索元数据 · 来源 · 局限</summary><ul class="muted">' +
          '<li>database：' + esc(q.query_metadata.database || "") + ' · collection：' + esc(q.query_metadata.collection || "") + '</li>' +
          '<li>preset_version：' + esc(String(q.query_metadata.preset_version || "—")) + ' · generated_at：' + esc(q.query_metadata.generated_at || "") + '</li>' +
          '<li>wc_limit：' + esc(q.query_metadata.wc_limit || "（未启用）") + ' · wc_enabled：' + (q.query_metadata.wc_enabled ? "是" : "否") + '</li>' +
          ((q.query_metadata.sources || []).length ? '<li>来源：' + q.query_metadata.sources.map(x => '<a href="' + esc(x.url) + '" target="_blank" rel="noopener noreferrer">' + esc(x.title) + '</a>').join(' · ') + '</li>' : '') +
          ((q.query_metadata.limitations || []).length ? '<li>' + q.query_metadata.limitations.map(x => esc(x)).join('</li><li>') + '</li>' : '') +
          '</ul></details>' : '') +
        '<h3>校验指标</h3>' +
        '<div class="hint">结构 ' + ((ver.structure && ver.structure.ok) ? "通过" : "未通过") +
        ' · 语法 ' + ((ver.syntax && ver.syntax.ok) ? "通过" : "提示") +
        ' · 词语依据 ' + ((ver.grounding && ver.grounding.ok) ? "通过" : "未通过") +
        ' · 共尝试 ' + esc(String(ver.attempts || 0)) + ' 次' +
        ' · 自纠 ' + (ver.corrected ? "是" : "否") + '</div>' +
        ((ver.grounding && ver.grounding.ungrounded && ver.grounding.ungrounded.length) ? '<div class="hint">未通过依据校验的词：' + esc(ver.grounding.ungrounded.join(", ")) + '</div>' : "") +
        (quality ? '<div class="hint">检索式预评估：检索词 ' + esc(String(quality.terms)) + ' 个 · 引号短语 ' + esc(String(quality.quoted_phrases)) + ' 个 · 分组 ' + esc(String(quality.groups)) + ' 个 · 通配符 ' + esc(String(quality.wildcards)) + ' 个 · 覆盖宽度「' + esc({ narrow: "窄", balanced: "均衡", broad: "宽" }[quality.breadth] || quality.breadth) + '」。（' + esc(quality.note || "") + '）</div>' : "") +
        ((q.trace && q.trace.length) ? '<h3>迭代轨迹</h3><ul class="muted">' + q.trace.map(tr =>
          '<li>第 ' + esc(String(tr.iteration)) + ' 轮 · ' + (tr.stage === "call" ? "模型调用" : "确定性校验") + ' · ' + (tr.accepted ? "通过" : "未通过") +
          (tr.issues && tr.issues.length ? '：' + esc(tr.issues.join("；")) : "") + (tr.model ? ' · ' + esc(tr.model) : "") + '</li>').join("") + '</ul>' : "") +
        '<div class="row tight" style="margin-top:12px">' +
        '<a class="btn primary" href="https://www.webofscience.com/wos/alldb/advanced-search" target="_blank" rel="noopener noreferrer">打开 WoS 高级检索 ↗</a>' +
        '<span class="muted">需先连接校园网 / 机构 VPN</span></div>' +
        (q.fallbackReason ? '<div class="banner error" style="margin:10px 0 0">' + esc(q.fallbackReason) + '，已回退到离线模板。</div>' : "") +
        '<div class="hint"><b>3 步到 WoS 检索：</b><ol style="margin:6px 0 0 18px;padding:0">' +
        '<li>打开 WoS 高级检索（按钮会新开标签页），并通过校园网或机构 VPN 登录。</li>' +
        '<li>复制上方 TS 检索式（若已勾选 WC= 范围限制，则使用限制版检索式），粘贴到支持字段标签的查询框（Query Builder 或查询预览），勿填入逐行 Fielded Search 字段行。WoS 不支持通过链接自动预填检索式。</li>' +
        '<li>点击 Search，核对命中数并抽查前 20 条标题；确认后导出「纯文本 / 全记录」(.txt)，回到第 3 步导入文献池。</li>' +
        '</ol></div>' +
        '<div class="hint">' + esc(q.note || "") + '</div>' +
        '<div style="margin-top:14px"><button class="primary" data-page="import">下一步 → 导入文献池</button></div></div>' : "");
  }
  function viewQuery() {
    if (state.backend && API.auth()) return viewQueryBackend();
    return viewQueryLocal();
  }
  function viewQueryLocal() {
    const p = state.project, q = p.query || {};
    const useLLM = !!L.settings.apiKey;
    const ts = q.ts || "";
    const check = ts ? C.checkTsSyntax(ts) : null;
    const presetIdx = Math.max(0, L.PRESETS.findIndex(x => x.endpoint === L.settings.endpoint));
    const preset = L.PRESETS[presetIdx];
    return '<div class="card"><h2>把研究问题拆成检索式</h2>' +
      '<p class="muted">默认使用离线模板生成，可直接使用；如需大模型润色，填写自己的 API Key（仅发送研究问题，不发送文献记录，无需后端代理）。</p>' +
      '<label>研究问题</label><textarea id="qQuestion" placeholder="例如：城市绿地连通性如何影响鸟类多样性？">' + esc(q.question || "") + '</textarea>' +
      '<div class="muted" style="margin-top:8px">示例问题（点击填入）：</div>' +
      '<div class="chips">' + SAMPLE_TOPICS.map((t, i) => '<button type="button" class="chip" data-sample="' + i + '">' + esc(t) + '</button>').join("") + '</div>' +
      '<details class="adv"' + (useLLM ? " open" : "") + '><summary>高级设置：使用自己的大模型 Key</summary>' +
      '<div class="row" style="margin-top:10px">' +
      '<div><label>服务商预设</label><select id="qPreset">' +
      L.PRESETS.map((x, i) => '<option value="' + i + '"' + (i === presetIdx ? " selected" : "") + '>' + esc(x.name) + '</option>').join("") +
      '</select></div>' +
      '<div><label>模型</label><input type="text" id="qModel" value="' + esc(L.settings.model) + '"></div>' +
      '<div><label>API Key（仅存内存，不写入浏览器存储或代码）</label><input type="password" id="qKey" value="' + esc(L.settings.apiKey) + '" placeholder="留空 = 离线模板"></div>' +
      '</div>' +
      '<div style="margin-top:10px"><label>API 端点（选择预设后自动填写，可手动修改）</label><input type="text" id="qEndpoint" value="' + esc(L.settings.endpoint) + '"></div></details>' +
      '<div class="row tight" style="margin-top:12px"><button class="primary" id="btnGen">生成 TS 检索式</button>' +
      '<button id="btnTestLLM">测试连接</button>' +
      (useLLM ? '<span class="pill Include">大模型模式</span>' : '<span class="pill none">离线模板模式</span>') +
      (preset && preset.keyUrl ? '<a href="' + esc(preset.keyUrl) + '" target="_blank" rel="noopener" class="muted">去申请 Key ↗</a>' : "") +
      '</div>' +
      '<div class="hint"><b>Key 安全说明：</b>密钥仅保存在当前页面内存中，刷新即清除；不会写入 localStorage、代码或导出文件。多人共用电脑时，使用后请刷新页面。</div></div>' +
      (ts ? '<div class="card"><h2>生成结果 <span class="pill ' + (q.source === "llm" ? "Include" : "none") + '">' + (q.source === "llm" ? "大模型" : "离线模板") + '</span></h2>' +
        '<h3>核心概念</h3><p>' + (q.concepts || []).map(c => '<code>' + esc(c) + '</code>').join(" ") + '</p>' +
        '<h3>可直接复制的 WoS TS 检索式</h3><pre id="tsOut">' + esc(ts) + '</pre>' +
        '<div class="row tight"><button id="btnCopyTs">复制检索式</button>' +
        (check ? '<span class="pill ' + (check.ok ? "Include" : "Exclude") + '">' + (check.ok ? "语法检查通过" : "语法提示") + '</span>' : "") + '</div>' +
        (check && check.issues.length ? '<ul class="muted">' + check.issues.map(i => '<li>' + esc(i) + '</li>').join("") + '</ul>' : "") +
        '<div class="row tight" style="margin-top:12px">' +
        '<a class="btn primary" href="https://www.webofscience.com/wos/alldb/advanced-search" target="_blank" rel="noopener noreferrer">打开 WoS 高级检索 ↗</a>' +
        '<span class="muted">需先连接校园网 / 机构 VPN</span></div>' +
        '<div class="hint"><b>3 步到 WoS 检索：</b><ol style="margin:6px 0 0 18px;padding:0">' +
        '<li>打开 WoS 高级检索（按钮会新开标签页），并通过校园网或机构 VPN 登录。</li>' +
        '<li>复制上方 TS 检索式，粘贴到支持字段标签的查询框（Query Builder 或查询预览），勿填入逐行 Fielded Search 字段行。WoS 不支持通过链接自动预填检索式。</li>' +
        '<li>点击 Search，核对命中数并抽查前 20 条标题；确认后导出「纯文本 / 全记录」(.txt)，回到第 3 步导入文献池。</li>' +
        '</ol></div>' +
        (q.fallbackReason ? '<div class="banner error" style="margin:10px 0 0">' + esc(q.fallbackReason) + '，已回退到离线模板。</div>' : "") +
        '<div class="hint">' + esc(q.note || "") + '</div>' +
        '<div style="margin-top:14px"><button class="primary" data-page="import">下一步 → 导入文献池</button></div></div>' : "") +
      (ts ? '' : '<div class="next-step"><span class="next-step-label">下一步</span><button class="btn" data-page="import">先去导入文献池 →</button><span class="muted">生成检索式后，再回到这里复制去 WoS 搜索。</span></div>');
  }

  /* ---------- 2. import ---------- */
  const fileIconSvg = () => '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>';
  function importCard(info) {
    if (state.importError) {
      return '<div class="file-card file-card-error" id="importFileCard">' +
        '<span class="file-icon">' + fileIconSvg() + '</span>' +
        '<div class="file-meta"><div class="file-name">' + esc(state.importError.filename || "文件") + '</div>' +
        '<div class="muted">' + esc(state.importError.message || "导入失败") + '</div></div>' +
        '<span class="pill Exclude">导入失败</span></div>';
    }
    if (!info) return "";
    const demo = isDemoPool();
    const size = info.size ? humanSize(info.size) : "";
    const fmtTime = info.imported_at ? String(info.imported_at).slice(0, 16).replace("T", " ") : "";
    return '<div class="file-card" id="importFileCard">' +
      '<span class="file-icon">' + fileIconSvg() + '</span>' +
      '<div class="file-meta">' +
      '<div class="file-name">' + esc(info.filename || "已导入文献池") + (demo ? ' <span class="pill none">演示数据（虚构）</span>' : "") + '</div>' +
      '<div class="muted">' + esc(info.format || "") + (size ? ' · ' + size : '') +
      ' · 原始 ' + esc(String(info.rawCount != null ? info.rawCount : "—")) + ' 条' +
      ' · 去重后 ' + esc(String(info.uniqueCount != null ? info.uniqueCount : "—")) + ' 条（重复 ' + esc(String(info.duplicates != null ? info.duplicates : "—")) + '）' +
      ' · 缺摘要 ' + esc(String(info.missingAbstract != null ? info.missingAbstract : "—")) + '</div>' +
      '<div class="muted">记录池指纹 <code>' + esc(info.fingerprint || "") + '</code>' + (fmtTime ? ' · 导入于 ' + esc(fmtTime) : '') + '</div>' +
      '</div>' +
      '<span class="pill Include">已导入</span></div>';
  }
  function viewImport() {
    const p = state.project, info = p.importInfo;
    const canImport = !collab.active || collab.role === "A";
    const collabNote = collab.active
      ? (canImport
        ? (collab.solo
          ? '<div class="hint">单人项目：导入将替换文献池，并清空已有标注；之后重新逐篇筛选即可。</div>'
          : '<div class="hint">协作模式：导入将替换双方共享的文献池，并清空已有标注、锁定与揭盲状态，立即对双方生效。</div>')
        : '<div class="hint">协作模式：文献池由负责人导入并自动同步到这里，你无需操作。</div>')
      : "";
    return '<div class="card"><h2>上传文献池</h2>' +
      '<p class="muted">推荐导入 WoS 导出的「纯文本·全记录」(.txt)，也支持 CSV。导入时自动检查格式、去重，并生成记录池指纹，便于核对是否为同一批文献。</p>' + collabNote +
      (canImport
        ? '<label class="dropzone" id="dropZone"><input type="file" id="impFile" accept=".txt,.csv,.ris">' +
          '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m0 0L7 9m5-5 5 5M4 17v3h16v-3"/></svg>' +
          '<b>拖放 WoS 纯文本 / CSV 到此处，或点击选择文件</b><span class="muted">支持 .txt、.csv、.ris，最大 20 MB</span></label>' +
          '<details class="adv" style="margin-top:8px"><summary>没有真实文献？载入虚构演示数据</summary>' +
          '<div class="row tight" style="margin-top:8px"><button class="btn-ghost" id="btnDemo">加载演示数据（12 条虚构记录）</button></div></details>'
        : "") +
      importCard(info) +
      (info && !state.importError ? '<div style="margin-top:12px"><button class="primary" data-page="criteria">下一步 → 配置筛选规则</button></div>' : "") +
      '</div>' +
      (p.records.length ? '<div class="card"><h2>文献池预览（前 5 条）</h2><table><tr><th>ID</th><th>标题</th><th>年份</th><th>DOI</th></tr>' +
        p.records.slice(0, 5).map(r => '<tr><td>' + esc(r.rec_id) + '</td><td>' + esc(r.title) + '</td><td>' + esc(r.year || "") + '</td><td>' + (r.doi ? '<a href="https://doi.org/' + encodeURIComponent(r.doi) + '" target="_blank" rel="noopener noreferrer">' + esc(r.doi) + '</a>' : "—") + '</td></tr>').join("") +
        '</table></div>' : "");
  }

  /* ---------- 3. criteria ---------- */
  function viewCriteria() {
    const p = state.project, c = p.criteria;
    const kws = (c.keywords || []).join(", ");
    const reasons = (c.exclusionReasons || []).join(", ");
    const ro = collab.active && collab.role !== "A" ? " disabled" : "";
    return '<div class="card"><h2>自定义筛选标准' + (ro ? ' <span class="pill none">只读 · 由负责人维护</span>' : "") + '</h2>' +
      '<p class="muted">写下纳入和排除标准，供筛选时对照。高亮关键词会在标题和摘要中标出。</p>' +
      (collab.active && !ro ? (collab.solo ? '<div class="hint">单人项目：规则只用于提醒你筛选，保存后即可开始。</div>' : '<div class="hint">协作模式：保存后同步给双方。</div>') : "") +
      '<label>纳入标准</label><textarea id="cIncl"' + ro + ' placeholder="例如：研究对象为鸟类；以城市或绿地为背景；测量了多样性或连通性">' + esc(c.inclusion || "") + '</textarea>' +
      '<label style="margin-top:10px">排除标准</label><textarea id="cExcl"' + ro + ' placeholder="例如：非实证综述；仅研究昆虫或土壤微生物；无摘要且无法获取全文">' + esc(c.exclusion || "") + '</textarea>' +
      '<div class="row" style="margin-top:10px">' +
      '<div><label>高亮关键词（逗号分隔）</label><input type="text" id="cKw"' + ro + ' value="' + esc(kws) + '" placeholder="bird, connectivity, urban"></div>' +
      '<div><label>排除原因选项（逗号分隔）</label><input type="text" id="cReasons"' + ro + ' value="' + esc(reasons) + '" placeholder="主题不符, 非实证研究, 无全文"></div></div>' +
      '<div class="hint">这些规则只用于提醒筛选者，不会自动判定文献。没有头绪时可以先点「生成候选规则草案」再修改。</div>' +
      (ro ? "" :
        '<div class="row tight" style="margin-top:10px"><button class="btn-ghost" id="btnSuggestKw">从研究问题推荐关键词</button>' +
        '<button id="btnDraftRules">生成候选规则草案</button></div>') +
      '<div class="hint">判定选项固定：<span class="pill Include">纳入 Include</span> <span class="pill Exclude">排除 Exclude</span> <span class="pill Unclear">存疑 Unclear（需查看全文）</span></div>' +
      (ro ? "" : '<div style="margin-top:14px"><button class="primary" id="btnSaveCriteria">保存规则并进入筛选</button></div>') + '</div>';
  }

  /* ---------- 4. screening ---------- */
  function viewScreen() {
    const p = state.project, coder = state.coder, labels = p.labels[coder];
    const recs = p.records;
    const filtered = recs.filter(r => {
      if (state.screenFilter === "open") return !labels[r.rec_id];
      if (state.screenFilter === "done") return !!labels[r.rec_id];
      return true;
    });
    const tabs = collab.active
      ? '<div class="tabs"><span class="pill ' + (coder === "A" ? "Include" : "Unclear") + '">筛选者 ' + coder + ' · ' + esc(p.coderName[coder]) + (p.locked[coder] ? LOCK : "") + ' · ' + (coder === "A" ? "负责人" : "参与者") + '</span></div>'
      : ["A", "B"].map(c =>
        '<button class="tab ' + (coder === c ? "active" : "") + '" data-coder="' + c + '">筛选者 ' + c +
        ' · ' + esc(p.coderName[c]) + (p.locked[c] ? LOCK : "") + '</button>').join("");
    const filterTabs = [["all", "全部"], ["open", "未标注"], ["done", "已标注"]].map(([k, t]) =>
      '<button class="tab ' + (state.screenFilter === k ? "active" : "") + '" data-sfilter="' + k + '">' + t + '</button>').join("");
    const canUnlock = !collab.active || collab.role === "A" || collab.role === coder;

    const finished = recs.length && Object.keys(labels).length >= recs.length;
    const other = coder === "A" ? "B" : "A";
    const doneBar = !finished ? "" : isSolo(p) && coder === "A"
      ? '<div class="done-bar"><b>全部读完了</b><button class="primary" data-page="map">查看文献地图 →</button>' +
        (collab.active ? '<span class="muted" style="margin-left:10px">想双人核对，可回到首页邀请同伴一起盲筛。</span>' : '<button data-coder="B">请第二个人复核</button>') + '</div>'
      : '<div class="done-bar"><b>筛选者 ' + coder + ' 已全部完成</b>' +
      (!collab.active && Object.keys(p.labels[other]).length < recs.length
        ? '<button class="primary" data-coder="' + other + '">交给筛选者 ' + other + ' →</button>'
        : '<button class="primary" data-page="validate">查看一致性 →</button>') + '</div>';
    const solo = isSolo(p) && coder === "A";
    const header = '<div class="card screen-head"><h2>文献筛选</h2><p class="muted">' +
      (collab.active
        ? (collab.solo
          ? '逐篇看摘要，标记纳入、排除或存疑。这是单人项目，你的判断会直接作为最终纳入集；可随时邀请同伴一起盲筛。'
          : 'A 与 B 独立标注，筛选时看不到对方判断。盲性由服务器强制保证：揭盲前不会返回对方标注。')
        : '逐篇看摘要，标记纳入、排除或存疑。') + '</p>' +
      (solo ? '' : '<div class="tabs">' + tabs + '</div>') +
      '<div class="row tight" style="justify-content:space-between;align-items:center">' +
      '<div class="tabs" style="margin:0">' + filterTabs + '</div>' +
      '<div class="muted">' + (filtered.length ? '第 ' + (state.screenIdx + 1) + ' / ' + filtered.length + ' 条 · ' : '') +
      '已标注 ' + Object.keys(labels).length + ' / ' + recs.length + ' 条</div>' +
      '<button class="btn-sm" id="btnUndo"' + (state.undo.length ? "" : " disabled") + '>↶ 撤销上一步</button>' +
      '<button class="btn-sm" id="btnPinToggle" type="button">' + (state.screenPin ? "完整显示" : "固定面板") + '</button>' +
      (collab.active && !p.locked[coder] && !collab.revealed ? '<button class="btn-sm" id="btnLockMine">提交并锁定我的筛选</button>' : "") + '</div>' +
      (p.locked[coder] ? '<div class="banner error" style="margin:10px 0 0">筛选者 ' + coder + ' 已锁定。确认交接完成后可解锁；不建议同一人同时担任 A、B。' +
        (canUnlock ? '<button class="btn-sm" data-unlock="' + coder + '" style="margin-left:8px">解锁</button>' : '') + '</div>' : "") +
      (collab.revealed && !collab.solo ? '<div class="banner" style="margin:10px 0 0">项目已揭盲，双方标注已同步；如需修订可在「复核分歧」撤销揭盲解冻。</div>' : "") + doneBar +
      '</div>';

    const wrap = (inner, hasRecord) => '<div class="screen-root' + (state.screenPin && hasRecord ? ' screen-pinned' : '') + '">' + inner + '</div>';
    if (!filtered.length) {
      if (!recs.length) {
        return wrap(header + '<div class="card"><div class="empty">文献池为空，还没有可筛选的记录。请先导入文献，或加载演示数据。' +
          '<div style="margin-top:12px"><button class="primary" data-page="import">前往导入文献池</button></div></div></div>');
      }
      return wrap(header + '<div class="card"><div class="empty">当前视图没有记录。' +
        (state.screenFilter === "open" ? "全部记录都已标注。" : state.screenFilter === "done" ? "还没有已标注的记录。" : "") +
        '<div style="margin-top:12px"><button class="primary" data-sfilter="all">查看全部记录</button></div></div></div>');
    }

    if (state.screenIdx >= filtered.length) state.screenIdx = 0;
    const r = filtered[state.screenIdx];
    const l = labels[r.rec_id] || {};
    const kws = p.criteria.keywords || [];
    const reasons = p.criteria.exclusionReasons || [];
    const doiUrl = r.doi ? "https://doi.org/" + encodeURIComponent(r.doi) : "";

    const metaHtml =
      '<div class="meta">' + esc(r.rec_id) + ' · ' + esc(r.year || "n.d.") + ' · ' + esc(r.journal || "") +
      (doiUrl ? ' · <a href="' + esc(doiUrl) + '" target="_blank" rel="noopener">DOI 原文 ↗</a>' : ' · 无 DOI') +
      (l.decision ? ' · 当前：<span class="pill ' + l.decision + '">' + l.decision + '</span>' : "") + '</div>' +
      '<h3>' + C.highlight(r.title, kws) + '</h3>';
    const kwHtml =
      '<div class="muted">作者关键词：' + esc(r.author_keywords || "—") + '</div>' +
      (kws.length ? '<div class="muted" style="margin-top:6px">命中高亮词：' + (C.matchedKeywords((r.title || "") + " " + (r.abstract || ""), kws).map(k => '<code>' + esc(k) + '</code>').join(" ") || "无") + '</div>' : "");
    const absHtml = '<div class="screen-pin-abs" data-rec="' + esc(r.rec_id) + '" tabindex="0" role="region" aria-label="摘要">' +
      '<div class="abs">' + C.highlight(r.abstract || "（无摘要）", kws) + '</div>' + '</div>';
    const bottomHtml =
      '<div style="margin-top:14px"><label>判定</label><div class="row tight">' +
      C.DECISIONS.map(d => '<button class="decision-btn' + (l.decision === d ? " sel-" + d : "") + '" data-decide="' + d + '" title="快捷键 ' + d[0] + '">' +
        ({ Include: "纳入", Exclude: "排除", Unclear: "存疑（需全文）" })[d] + '</button>').join("") + '</div>' +
      (l.decision === "Exclude" && reasons.length ? '<div style="margin-top:10px"><label>排除原因</label><select id="sReason" aria-label="排除原因">' +
        '<option value="">选择原因（可选）</option>' + reasons.map(x => '<option ' + (l.reason === x ? "selected" : "") + '>' + esc(x) + '</option>').join("") + '</select></div>' : "") +
      '<div style="margin-top:10px"><label>备注</label><input type="text" id="sNote" aria-label="备注" value="' + esc(l.note || "") + '" placeholder="一句话理由"></div>' +
      '<div class="row tight" style="margin-top:12px"><button class="btn-ghost" id="btnPrev">← 上一条</button>' +
      '<button class="primary" id="btnSaveLabel">保存标注</button>' +
      '<button class="btn-ghost" id="btnNext">下一条 →</button>' +
      '<span class="muted" style="margin-left:auto">快捷键：I 纳入 · E 排除 · U 存疑 · 自动保存到本机</span></div></div>';
    /* Pinned view keeps keywords above the scrolling abstract; the full view keeps the original order. */
    return wrap(header + highlightBar(kws) + '<div class="record" data-flip="rec-' + esc(r.rec_id) + '">' +
      '<div class="screen-pin-top">' + metaHtml + (state.screenPin ? kwHtml : "") + '</div>' +
      absHtml + (state.screenPin ? "" : '<div class="screen-pin-kw">' + kwHtml + '</div>') +
      '<div class="screen-pin-bottom">' + bottomHtml + '</div></div>', true);
  }
  /* Highlight words live in the screening criteria; their colours are a local display preference. */
  const HL = ["#ff4da6", "#c9a2ff", "#ffe066", "#7ef0c4", "#8fd3ff"], HL_KEY = "litmap_hlcolors";
  let hlColors = {};
  try { hlColors = JSON.parse(localStorage.getItem(HL_KEY)) || {}; } catch (e) { hlColors = {}; }
  function hlColor(word) {
    const w = String(word).toLowerCase(), list = (state.project.criteria.keywords || []).map(k => k.toLowerCase());
    return HL[(hlColors[w] != null ? hlColors[w] : Math.max(0, list.indexOf(w))) % HL.length];
  }
  const canEditWords = () => !collab.active || collab.role === "A";
  function highlightBar(kws) {
    return '<div class="hlbar"><b>高亮词</b>' + kws.map((k, i) =>
      '<span class="hlchip" style="--c:' + hlColor(k) + '"><button type="button" data-hlcolor="' + i + '" title="点击换颜色">' + esc(k) + '</button>' +
      (canEditWords() ? '<button type="button" data-hldel="' + i + '" aria-label="删除 ' + esc(k) + '">×</button>' : '') + '</span>').join("") +
      (canEditWords() ? '<input type="text" id="hlNew" placeholder="＋ 添加词，回车确认" aria-label="添加高亮词">' : '') + '</div>';
  }
  function paintMarks() { document.querySelectorAll("#content mark").forEach(m => { m.style.background = hlColor(m.textContent); }); }
  async function saveWords(words) {
    const p = state.project, crit = Object.assign({}, p.criteria, { keywords: words });
    if (collab.active) {
      try { await API.saveCriteria(crit); } catch (err) { return collabErr("高亮词保存失败", err); }
      p.criteria = crit;
    } else { p.criteria = crit; persist(); }
    render();
  }
  document.addEventListener("click", e => {
    const t = e.target.closest("[data-hlcolor], [data-hldel]");
    if (!t || !state.project) return;
    const words = (state.project.criteria.keywords || []).slice();
    if (t.dataset.hldel !== undefined) { words.splice(Number(t.dataset.hldel), 1); saveWords(words); return; }
    const w = words[Number(t.dataset.hlcolor)].toLowerCase();
    hlColors[w] = (HL.indexOf(hlColor(w)) + 1) % HL.length;
    try { localStorage.setItem(HL_KEY, JSON.stringify(hlColors)); } catch (err) { /* keep for this visit */ }
    render();
  });
  document.addEventListener("keydown", async e => {
    if (e.target.id !== "hlNew" || e.key !== "Enter" || e.isComposing) return;
    const w = e.target.value.trim(), words = state.project.criteria.keywords || [];
    if (!w || words.some(k => k.toLowerCase() === w.toLowerCase())) return;
    await saveWords(words.concat(w));
    const box = $("hlNew"); if (box) box.focus();
  });

  /* Apply a decision to the active record, preserving typed note / exclusion reason.
     advance=true moves to the next item (keyboard shortcut flow). */
  function saveLabelMeta() {
    const p = state.project, coder = state.coder;
    if (!p || p.locked[coder] || (collab.active && collab.revealed && !collab.solo)) return;
    const r = visibleRecords()[state.screenIdx];
    if (!r) return;
    const cur = p.labels[coder][r.rec_id];
    if (!cur || !cur.decision) return;
    const reason = $("sReason") ? $("sReason").value : (cur.reason || "");
    const note = $("sNote") ? $("sNote").value : (cur.note || "");
    if (reason === (cur.reason || "") && note === (cur.note || "")) return;
    p.labels[coder][r.rec_id] = Object.assign({}, cur, { reason: reason, note: note, at: new Date().toISOString() });
    persist();
    syncLabel(r.rec_id, p.labels[coder][r.rec_id]);
    toast("已保存排除理由", true);
    render();
  }
  function applyDecision(decision, advance) {
    const coder = state.coder, p = state.project;
    if (!p || p.locked[coder] || (collab.active && collab.revealed && !collab.solo)) return false;
    const list = visibleRecords();
    if (!list.length) return false;
    if (state.screenIdx >= list.length) state.screenIdx = 0;
    const r = list[state.screenIdx];
    const oldLabel = p.labels[coder][r.rec_id];
    const prev = oldLabel ? JSON.parse(JSON.stringify(oldLabel)) : null;
    const reasonEl = $("sReason"), noteEl = $("sNote");
    const reason = reasonEl ? reasonEl.value : (oldLabel && oldLabel.reason) || "";
    const note = noteEl ? noteEl.value : (oldLabel && oldLabel.note) || "";
    state.undo.push({ coder, recId: r.rec_id, prev });
    if (state.undo.length > 50) state.undo.shift();
    p.labels[coder][r.rec_id] = { decision, reason, note, at: new Date().toISOString() };
    persist();
    syncLabel(r.rec_id, p.labels[coder][r.rec_id]);
    if (advance) advanceAfterTag(list, r.rec_id);
    toast("已保存：" + r.rec_id + " → " + ({ Include: "纳入", Exclude: "排除", Unclear: "存疑" })[decision], true);
    render();
    return true;
  }
  /* After tagging, move to the record that followed the tagged one (or the last one left). */
  function advanceAfterTag(oldList, recId) {
    const i = oldList.findIndex(r => r.rec_id === recId);
    const nextId = (i >= 0 && i + 1 < oldList.length) ? oldList[i + 1].rec_id : null;
    const newList = visibleRecords();
    if (!newList.length) { state.screenIdx = 0; return; }
    if (nextId) {
      const j = newList.findIndex(r => r.rec_id === nextId);
      if (j >= 0) { state.screenIdx = j; return; }
    }
    state.screenIdx = Math.min(state.screenIdx, newList.length - 1);
  }
  function bindScreenKeys() {
    document.querySelectorAll("[data-decide]").forEach(b => b.onclick = () => {
      // Advance like the keyboard does, but stay when an exclusion reason still has to be picked.
      const d = b.dataset.decide, reasons = state.project.criteria.exclusionReasons || [];
      applyDecision(d, !(d === "Exclude" && reasons.length));
    });
  }
  const KEY_TO_DECISION = { i: "Include", e: "Exclude", u: "Unclear" };
  document.addEventListener("keydown", e => {
    if (state.page !== "screen" || !state.project) return;
    if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
    const t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
    const d = KEY_TO_DECISION[String(e.key || "").toLowerCase()];
    if (!d || e.repeat) return;
    if (state.project.locked[state.coder]) return;
    if (!visibleRecords().length) return;
    e.preventDefault();
    applyDecision(d, true);
  });
  function visibleRecords() {
    const p = state.project, labels = p.labels[state.coder];
    return p.records.filter(r => state.screenFilter === "open" ? !labels[r.rec_id]
      : state.screenFilter === "done" ? !!labels[r.rec_id] : true);
  }

  /* ---------- 5. validate ---------- */
  function viewValidateCollab() {
    const p = state.project, role = collab.role, prog = collab.progress || {};
    const isA = role === "A";
    const status = '<div class="card"><h2>协作筛选进度 <span class="pill ' + (collab.revealed ? "Include" : "none") + '">' +
      (collab.revealed ? "已揭盲" : "盲态（未揭盲）") + '</span></h2>' +
      '<div class="grid-3 readonly-panel">' +
      '<div class="stat"><div class="num">' + (prog.total != null ? prog.total : p.records.length) + '</div><div class="lbl">文献总数</div></div>' +
      '<div class="stat"><div class="num">' + ((prog.labeled && prog.labeled.A) || 0) + (prog.locked && prog.locked.A ? LOCK : "") + '</div><div class="lbl">A 已标注</div></div>' +
      '<div class="stat"><div class="num">' + ((prog.labeled && prog.labeled.B) || 0) + (prog.locked && prog.locked.B ? LOCK : "") + '</div><div class="lbl">B 已标注</div></div></div>' +
      (collab.revealed
        ? '<p class="muted">已于 ' + esc((collab.revealedAt || "").slice(0, 16).replace("T", " ")) + ' 揭盲，双方标注已同步；如需修订可撤销揭盲解冻。</p>' +
          '<div class="hint">撤销揭盲只解冻标注，无法撤回已经看到的彼此判断。</div>' +
          (isA && !collab.solo
            ? '<div class="row tight"><button class="primary" id="btnUnreveal">撤销揭盲 / 解冻修订</button></div>'
            : '')
        : '<p class="muted">双方都锁定后自动揭盲；负责人也可提前揭盲。揭盲前服务器会拒绝返回对方标注。</p>' +
          (isA
            ? '<div class="row tight"><button class="primary" id="btnReveal">揭盲（查看双方结果）</button></div>'
            : '<div class="hint">等待负责人揭盲，或双方各自锁定后自动揭盲。</div>')) +
      '</div>';
    if (!collab.revealed) return status;

    const rep = C.agreementReport(p.labels.A, p.labels.B, p.records);
    const recById = Object.fromEntries(p.records.map(r => [r.rec_id, r]));
    const conf = '<table><tr><th>A \\ B</th>' + C.DECISIONS.map(d => '<th>' + d + '</th>').join("") + '</tr>' +
      C.DECISIONS.map(a => '<tr><th>' + a + '</th>' + C.DECISIONS.map(b => '<td>' + rep.confusion[a][b] + '</td>').join("") + '</tr>').join("") + '</table>';
    const listRows = ids => ids.map(id => {
      const r = recById[id], a = p.labels.A[id], b = p.labels.B[id], arb = p.arbitration[id];
      let arbCell;
      if (arb) {
        arbCell = '<span class="pill ' + arb.decision + '">' + arb.decision + '</span><div class="muted">' + esc(arb.by) + ' · ' + esc((arb.at || "").slice(0, 16).replace("T", " ")) + '</div>';
      } else if (isA) {
        arbCell = '<div class="arb-zone"><select data-arb="' + esc(id) + '"><option value="">仲裁…</option>' + C.DECISIONS.map(d => '<option>' + d + '</option>').join("") + '</select>' +
          '<input type="text" data-arbnote="' + esc(id) + '" placeholder="仲裁理由">' +
          '<button class="primary btn-sm" data-arbsave="' + esc(id) + '">保存</button></div>';
      } else {
        arbCell = '<span class="muted">由负责人仲裁</span>';
      }
      return '<tr><td>' + esc(id) + '</td><td>' + esc(r ? r.title : "") + (r ? '<div class="muted" style="font-size:11px">' + doiLink(r) + '</div>' : '') + '</td>' +
        '<td><span class="pill ' + a.decision + '">' + a.decision + '</span></td>' +
        '<td><span class="pill ' + b.decision + '">' + b.decision + '</span></td>' +
        '<td>' + arbCell + '</td></tr>';
    }).join("");
    const arbIds = Array.from(new Set(rep.disagreements.concat(rep.unclear)));
    return status +
      '<div class="muted" style="margin-bottom:6px">只读统计（系统自动计算）</div>' +
      '<div class="grid-3 readonly-panel">' +
      '<div class="stat"><div class="num">' + rep.nBoth + '</div><div class="lbl">双人已标注条数</div></div>' +
      '<div class="stat"><div class="num">' + fmt(rep.agreement) + '</div><div class="lbl">一致率</div></div>' +
      '<div class="stat"><div class="num">' + kf(rep.kappa3) + '</div><div class="lbl">Kappa（三分类）</div></div></div>' +
      '<div class="card readonly-panel" style="margin-top:16px"><h2>一致性指标 <span class="pill none">只读</span></h2>' +
      '<p class="muted">三分类 Kappa：' + kf(rep.kappa3) + ' · 仅纳入/排除 Kappa：' + kf(rep.kappaIncExc) + '（n=' + rep.nIncExc + '）· 混淆矩阵如下。</p>' +
      (rep.unbalanced ? '<div class="banner">类别不平衡：纳入比例偏低或偏高时 Kappa 会系统性偏低，请结合一致率与混淆矩阵解读；样本量 n=' + rep.nBoth + ' ，结论需谨慎。</div>' : "") +
      conf + '</div>' +
      '<div class="card ' + (isA ? "action-panel" : "readonly-panel") + '"><h2>分歧（' + rep.disagreements.length + '）与存疑（' + rep.unclear.length + '）汇总' +
      (isA ? ' <span class="pill Exclude">需人工仲裁</span>' : ' <span class="pill none">只读</span>') + '</h2>' +
      '<p class="muted">' + (isA ? '仲裁结果会记录仲裁人、时间与理由，并进入最终导出。' : '仲裁由负责人操作。') + '</p>' +
      (arbIds.length
        ? '<table><tr><th>ID</th><th>标题</th><th>A</th><th>B</th><th>' + (isA ? '仲裁（可操作）' : '仲裁（只读）') + '</th></tr>' + listRows(arbIds) + '</table>'
        : '<div class="empty">仲裁用于解决 A/B 分歧；当前无分歧，无需仲裁。</div>') + '</div>';
  }
  function viewValidate() {
    if (collab.active && !collab.solo) return viewValidateCollab();
    if (collab.solo) {
      const p = state.project;
      const n = Object.keys(p.labels.A).length;
      return '<div class="card"><h2>复核分歧 <span class="pill none">单人项目 · 无需双人对照</span></h2>' +
        '<p class="muted">你已完成 ' + n + ' 条筛选。单人项目不需要揭盲或仲裁：你的「纳入」判定会直接作为最终纳入集。</p>' +
        '<div class="row tight"><button class="primary" data-page="map">查看文献地图 →</button>' +
        '<button data-page="screen">回筛选再看看</button></div></div>';
    }
    const p = state.project, rep = C.agreementReport(p.labels.A, p.labels.B, p.records);
    const recById = Object.fromEntries(p.records.map(r => [r.rec_id, r]));
    const fmt = v => (v === undefined || Number.isNaN(v)) ? "—" : (v * 100).toFixed(1) + "%";
    const kf = v => Number.isNaN(v) ? "—" : v.toFixed(3);
    const conf = '<table><tr><th>A \\ B</th>' + C.DECISIONS.map(d => '<th>' + d + '</th>').join("") + '</tr>' +
      C.DECISIONS.map(a => '<tr><th>' + a + '</th>' + C.DECISIONS.map(b => '<td>' + rep.confusion[a][b] + '</td>').join("") + '</tr>').join("") + '</table>';
    const listRows = ids => ids.map(id => {
      const r = recById[id], a = p.labels.A[id], b = p.labels.B[id], arb = p.arbitration[id];
      return '<tr><td>' + esc(id) + '</td><td>' + esc(r ? r.title : "") + (r ? '<div class="muted" style="font-size:11px">' + doiLink(r) + '</div>' : '') + '</td>' +
        '<td><span class="pill ' + a.decision + '">' + a.decision + '</span></td>' +
        '<td><span class="pill ' + b.decision + '">' + b.decision + '</span></td>' +
        '<td>' + (arb ? '<span class="pill ' + arb.decision + '">' + arb.decision + '</span><div class="muted">' + esc(arb.by) + ' · ' + esc((arb.at || "").slice(0, 16).replace("T", " ")) + '</div>'
          : '<div class="arb-zone"><select data-arb="' + esc(id) + '"><option value="">仲裁…</option>' + C.DECISIONS.map(d => '<option>' + d + '</option>').join("") + '</select>' +
            '<input type="text" data-arbnote="' + esc(id) + '" placeholder="仲裁理由">' +
            '<button class="primary btn-sm" data-arbsave="' + esc(id) + '">保存</button></div>') + '</td></tr>';
    }).join("");
    const fp = p.importInfo ? p.importInfo.fingerprint : C.poolFingerprint(p.records);
    const arbIds = Array.from(new Set(rep.disagreements.concat(rep.unclear)));
    return (isSolo(p) ? '<div class="card"><p class="muted">这一步用于两人对照结果。一个人做综述可以直接跳过。</p><button class="primary" data-page="map">查看文献地图 →</button></div>' : '') + kappaHero(rep, p) + '<div class="muted" style="margin-bottom:6px">只读统计（系统自动计算）</div>' +
      '<div class="grid-3 readonly-panel">' +
      '<div class="stat"><div class="num">' + rep.nBoth + '</div><div class="lbl">双人已标注条数</div></div>' +
      '<div class="stat"><div class="num">' + fmt(rep.agreement) + '</div><div class="lbl">一致率</div></div>' +
      '<div class="stat"><div class="num">' + kf(rep.kappa3) + '</div><div class="lbl">Kappa（三分类）</div></div></div>' +
      '<div class="card readonly-panel" style="margin-top:16px"><h2>一致性指标 <span class="pill none">只读</span></h2>' +
      '<p class="muted">三分类 Kappa：' + kf(rep.kappa3) + ' · 仅纳入/排除 Kappa：' + kf(rep.kappaIncExc) + '（n=' + rep.nIncExc + '）· 混淆矩阵如下。</p>' +
      (rep.unbalanced ? '<div class="banner">类别不平衡：纳入比例偏低或偏高时 Kappa 会系统性偏低，请结合一致率与混淆矩阵解读；样本量 n=' + rep.nBoth + ' ，结论需谨慎。</div>' : "") +
      conf + '</div>' +
      '<div class="card action-panel"><h2>分歧（' + rep.disagreements.length + '）与存疑（' + rep.unclear.length + '）汇总 <span class="pill Exclude">需人工仲裁</span></h2>' +
      '<p class="muted">仲裁结果会记录仲裁人、时间与理由，并进入最终导出。</p>' +
      (arbIds.length
        ? '<p class="muted">请在下表「仲裁」列选择最终判定、填写理由，然后点击「保存」。</p>' +
          '<table><tr><th>ID</th><th>标题</th><th>A</th><th>B</th><th>仲裁（可操作）</th></tr>' + listRows(arbIds) + '</table>'
        : '<div class="empty">仲裁用于解决 A/B 分歧；当前无分歧，无需仲裁。</div>') + '</div>' +
      '<details class="card adv" id="xchg"' + (state.xchgOpen ? " open" : "") + '><summary>两人各用一台电脑？交换标签与交接锁定</summary>' +
      '<p class="muted">每位筛选者各自在浏览器中筛选，导出标签文件后在此导入合并；可用记录池指纹核对是否为同一批文献。</p>' +
      '<div class="hint">本池指纹：<code>' + esc(fp) + '</code></div>' +
      '<div class="exchange-groups">' +
      '<div class="exchange-group"><div class="grp-title">导出</div><div class="muted">把当前筛选者的标签导出为 CSV 文件，用于发给对方或留作备份。</div>' +
      '<div class="row tight"><button data-expcoder="A">导出 A 标签 CSV</button><button data-expcoder="B">导出 B 标签 CSV</button></div></div>' +
      '<div class="exchange-group"><div class="grp-title">导入</div><div class="muted">选择对方导出的 CSV，合并到当前项目中。</div>' +
      '<div class="row tight"><button data-impcoder="A">导入 A 标签</button><button data-impcoder="B">导入 B 标签</button></div></div>' +
      '<div class="exchange-group"><div class="grp-title">交接锁定</div><div class="muted">锁定后该筛选者不能再修改标注；确认交接完成后再解锁。</div>' +
      '<div class="row tight"><button id="btnLockA">锁定 A</button><button id="btnLockB">锁定 B</button></div></div>' +
      '</div>' +
      '<input type="file" id="coderFile" accept=".csv" hidden>' +
      '<div class="muted" id="coderMsg" style="margin-top:8px"></div></details>';
  }

  /* ---------- 6. export ---------- */
  function viewExport() {
    const p = state.project;
    if (collab.active && !collab.revealed) {
      return '<div class="card"><div class="empty">尚未揭盲，暂不能导出汇总结果。请先在「复核分歧」完成揭盲（双方锁定或负责人揭盲）。</div></div>';
    }
    const rows = p.records.map(r => {
      const a = p.labels.A[r.rec_id] || {}, b = p.labels.B[r.rec_id] || {}, arb = p.arbitration[r.rec_id] || {};
      return { rec_id: r.rec_id, title: r.title, year: r.year || "", journal: r.journal || "", doi: r.doi || "",
        author_keywords: r.author_keywords || "",
        decision_A: a.decision || "", reason_A: a.reason || "", note_A: a.note || "",
        decision_B: b.decision || "", reason_B: b.reason || "", note_B: b.note || "",
        arbitration: arb.decision || "", arbitrator: arb.by || "", arbitration_at: arb.at || "", arbitration_reason: arb.reason || "" };
    });
    return '<div class="card"><h2>导出汇总结果</h2><p class="muted">包含文献元数据、A/B 判定与仲裁结果，可用 Excel / R / Python 直接打开。</p>' +
      '<div class="row tight"><button class="primary" id="btnExpCsv">导出汇总 CSV</button>' +
      (collab.active ? '<button class="primary" id="btnExpFinal">导出最终纳入集 CSV</button>' : "") +
      '<button id="btnExpJson">导出项目备份 JSON</button></div>' +
      '<h3>预览（前 5 行）</h3><table><tr><th>ID</th><th>标题</th><th>A</th><th>B</th><th>仲裁</th></tr>' +
      rows.slice(0, 5).map(r => '<tr><td>' + esc(r.rec_id) + '</td><td>' + esc(r.title) + '<div class="muted" style="font-size:11px">' + doiLink(r) + '</div></td><td>' + esc(r.decision_A) + '</td><td>' + esc(r.decision_B) + '</td><td>' + esc(r.arbitration) + '</td></tr>').join("") +
      '</table></div>';
  }

  /* ---------- 7. literature map (three-panel report) ---------- */
  const PRISMA_ITEMS = [
    ["Title", "1", "标题：标识为系统综述", 0], ["Abstract", "2", "摘要：PRISMA 2020 摘要清单", 0],
    ["Introduction", "3", "理由：现有知识背景下的综述理由", 0], ["Introduction", "4", "目标：明确陈述目标/问题", 0],
    ["Methods", "5", "纳入排除标准", 1], ["Methods", "6", "信息来源（数据库等）", 1],
    ["Methods", "7", "检索策略", 1], ["Methods", "8", "筛选过程（几人、是否独立）", 1],
    ["Methods", "9", "数据收集过程", 0], ["Methods", "10a", "结局指标", 0], ["Methods", "10b", "其他变量", 0],
    ["Methods", "11", "偏倚风险评估方法", 0], ["Methods", "12", "效应量", 0], ["Methods", "13a-f", "合成方法", 0],
    ["Methods", "14", "报告偏倚评估", 0], ["Methods", "15", "证据确定性评估", 0],
    ["Results", "16a", "研究筛选流程（流程图）", 1], ["Results", "16b", "排除研究及理由", 1],
    ["Results", "17", "纳入研究特征", 1], ["Results", "18", "纳入研究偏倚风险", 0],
    ["Results", "19", "单项研究结果", 0], ["Results", "20a-d", "合成结果", 0],
    ["Results", "21", "报告偏倚结果", 0], ["Results", "22", "证据确定性结果", 0],
    ["Discussion", "23a-d", "讨论（解读/局限/意义）", 0],
    ["Other", "24a-c", "注册与方案", 0], ["Other", "25", "资助", 0], ["Other", "26", "利益冲突", 0],
    ["Other", "27", "数据/代码可用性", 0],
  ];
  function prismaChecklist() {
    return '<details class="adv" style="margin-top:12px"><summary>PRISMA 2020 清单状态（27 项）</summary>' +
      '<p class="muted">「自动」= LitMap 已记录/可自动计算；「需填写」= 写作时人工补充。完整说明见 PRISMA 2020 expanded checklist。</p>' +
      '<table class="prisma-checklist"><tr><th>部分</th><th>#</th><th>条目</th><th>状态</th></tr>' +
      PRISMA_ITEMS.map(it => '<tr><td class="muted">' + esc(it[0]) + '</td><td>' + esc(it[1]) + '</td><td>' + esc(it[2]) + '</td>' +
        '<td>' + (it[3] ? '<span class="pill Include">自动</span>' : '<span class="pill none">需填写</span>') + '</td></tr>').join("") +
      '</table></details>';
  }
  function prismaPanel(p) {
    const info = p.importInfo || {};
    const raw = info.rawCount != null ? info.rawCount : p.records.length;
    const dup = info.duplicates != null ? info.duplicates : 0;
    const n = p.records.length;
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    const exc = p.records.filter(r => finalDecision(p, r) === "Exclude");
    const assessed = Math.max(0, n - exc.length);
    const box = (label, num, sub) => '<div class="prisma-box"><b>' + num + '</b><span>' + label + '</span>' + (sub ? '<em>' + sub + '</em>' : '') + '</div>';
    return '<div class="card"><h2>PRISMA 2020 流程图 <span class="pill none">自动统计</span></h2>' +
      '<p class="muted">标准 PRISMA 流程（Item 16a），由文献池与筛选结果自动计算。</p>' +
      '<div class="prisma-flow">' +
        '<div class="prisma-col"><h3>Identification 识别</h3>' +
          box('Records identified 数据库检索', raw) + box('Other sources 其他来源', 0) + '</div>' +
        '<div class="prisma-col"><h3>Screening 筛选</h3>' +
          box('After duplicates removed 去重后', n, '重复 ' + dup) +
          box('Records screened 初筛', n) +
          box('Excluded 排除', exc.length) + '</div>' +
        '<div class="prisma-col"><h3>Eligibility 纳入评估</h3>' +
          box('Full-text assessed 全文评估', assessed) +
          box('Excluded with reasons 排除（含理由）', exc.length) + '</div>' +
        '<div class="prisma-col"><h3>Included 纳入</h3>' +
          box('Studies included 纳入研究', inc.length) + '</div>' +
      '</div>' + prismaChecklist() + '</div>';
  }
  function resultsSummaryPanel(p) {
    const info = p.importInfo || {};
    const raw = info.rawCount != null ? info.rawCount : p.records.length;
    const dup = info.duplicates != null ? info.duplicates : 0;
    const n = p.records.length;
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    const exc = p.records.filter(r => finalDecision(p, r) === "Exclude");
    const uncl = p.records.filter(r => finalDecision(p, r) === "Unclear");
    const rep = C.agreementReport(p.labels.A, p.labels.B, p.records);
    const stat = (t, v, hi) => '<div class="stat' + (hi ? ' stat-hi' : '') + '"><div class="num">' + v + '</div><div class="lbl">' + t + '</div></div>';
    const cells = [stat("数据库检索", raw), stat("去重后", n), stat("重复", dup), stat("初筛排除", exc.length),
      stat("全文评估", Math.max(0, n - exc.length)), stat("最终纳入", inc.length, true), stat("存疑", uncl.length)];
    if (!isSolo(p)) { cells.push(stat("双人一致率", fmt(rep.agreement)), stat("Kappa", kf(rep.kappa3))); }
    return '<div class="card"><h2>筛选结果总览 <span class="pill none">自动统计</span></h2>' +
      '<p class="muted">由文献池与筛选/仲裁结果自动汇总。</p><div class="grid-4">' + cells.join("") + '</div></div>';
  }
  function studyTablePanel(p) {
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    return '<div class="card"><h2>纳入文献 <span class="pill Include">Table 1 · Item 17 · ' + inc.length + ' 篇</span></h2>' +
      '<p class="muted">每篇纳入研究的元数据（固定数据契约字段）。</p>' +
      (inc.length
        ? '<div class="table-scroll"><table class="report-table"><tr><th>年份</th><th>ID</th><th>标题</th><th>期刊</th><th>DOI</th><th>关键词</th></tr>' +
          inc.map(r => '<tr><td>' + esc(r.year || "") + '</td><td>' + esc(r.rec_id) + '</td><td>' + esc(r.title) + '</td><td>' + esc(r.journal || "") + '</td><td>' + (r.doi ? '<a href="https://doi.org/' + encodeURIComponent(r.doi) + '" target="_blank" rel="noopener noreferrer">' + esc(r.doi) + '</a>' : '—') + '</td><td>' + esc(r.author_keywords || "") + '</td></tr>').join("") +
          '</table></div>'
        : '<div class="empty">尚无纳入研究。</div>') + '</div>';
  }
  function excludedTablePanel(p) {
    const exc = p.records.filter(r => finalDecision(p, r) === "Exclude");
    const reasonOf = r => {
      const arb = p.arbitration[r.rec_id];
      if (arb && arb.decision) return arb.reason || "";
      const a = p.labels.A[r.rec_id] || {}, b = p.labels.B[r.rec_id] || {};
      return a.reason || b.reason || "";
    };
    const reasonKey = r => (reasonOf(r) || "").trim() || "未填写理由";
    const counts = {};
    exc.forEach(r => { const k = reasonKey(r); counts[k] = (counts[k] || 0) + 1; });
    const cur = counts[state.excludeReason] != null ? state.excludeReason : "";
    const shown = cur ? exc.filter(r => reasonKey(r) === cur) : exc;
    const chip = (k, label) => '<button type="button" class="chip' + (cur === k ? " on" : "") + '" data-excreason="' + esc(k) + '">' + esc(label) + '</button>';
    const chips = exc.length ? '<div class="chips">' + chip("", "全部 " + exc.length) + Object.keys(counts).map(k => chip(k, k + " " + counts[k])).join("") + '</div>' : "";
    return '<div class="card"><h2>排除研究 <span class="pill Exclude">Table 2 · Item 16b</span></h2>' +
      '<p class="muted">在标题/摘要筛选阶段排除的记录及理由。</p>' + chips +
      (exc.length
        ? (cur ? '<div class="muted" style="margin-bottom:6px">只看：' + esc(cur) + '（' + shown.length + ' / ' + exc.length + '）</div>' : '') +
          '<div class="table-scroll"><table class="report-table"><tr><th>年份</th><th>ID</th><th>标题</th><th>DOI</th><th>排除理由</th></tr>' +
          shown.map(r => '<tr><td>' + esc(r.year || "") + '</td><td>' + esc(r.rec_id) + '</td><td>' + esc(r.title) + '</td><td>' + doiLink(r) + '</td><td>' + esc(reasonOf(r) || "未填写理由") + '</td></tr>').join("") +
          '</table></div>'
        : '<div class="empty">暂无排除记录。</div>') + '</div>';
  }
  function studyWallPanel(p) {
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    const years = Array.from(new Set(inc.map(r => r.year))).filter(y => y != null).sort();
    const yearColor = y => { const i = years.indexOf(y); return HL[(i < 0 ? 0 : i) % HL.length]; };
    return '<div class="card"><h2>纳入文献卡片 <span class="pill Include">' + inc.length + '</span></h2>' +
      '<p class="muted">每张卡片代表一篇纳入文献，按年份着色；点击卡片标题旁的 DOI 可跳转原文。</p>' +
      (inc.length
        ? '<div class="study-wall">' + inc.map(r =>
            '<div class="study-tile" style="--c:' + yearColor(r.year) + '">' +
              '<span class="study-ico">' + docIconSvg() + '</span>' +
              '<div class="study-body"><div class="study-year">' + esc(r.year || "n.d.") + ' · ' + esc(r.rec_id) + '</div>' +
              '<div class="study-title">' + esc(r.title) + '</div>' +
              '<div class="study-meta">' + esc(r.journal || "") + ' · ' + doiLink(r) + '</div></div></div>').join("") + '</div>'
        : '<div class="empty">尚无纳入文献。完成筛选后这里会列出纳入研究。</div>') + '</div>';
  }
  /* ---------- report export: reproducible figures (Python/R) + Word ---------- */
  function exclusionReason(p, r) {
    const arb = p.arbitration[r.rec_id];
    if (arb && arb.decision) return arb.reason || "";
    const a = p.labels.A[r.rec_id] || {}, b = p.labels.B[r.rec_id] || {};
    return a.reason || b.reason || "";
  }
  function reportData(p) {
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    const exc = p.records.filter(r => finalDecision(p, r) === "Exclude");
    const uncl = p.records.filter(r => finalDecision(p, r) === "Unclear");
    const years = {};
    inc.forEach(r => { if (r.year) years[r.year] = (years[r.year] || 0) + 1; });
    const journals = {};
    inc.forEach(r => { const j = (r.journal || "").trim() || "未标注"; journals[j] = (journals[j] || 0) + 1; });
    const keywords = {};
    inc.forEach(r => (r.author_keywords || "").split(/[;,，/]+/).map(s => s.trim()).filter(Boolean).forEach(k => { keywords[k] = (keywords[k] || 0) + 1; }));
    return { inc, exc, uncl, years, journals, keywords };
  }
  function reportCsv(p) {
    const rows = p.records.map(r => ({ rec_id: r.rec_id, title: r.title, year: r.year || "", journal: r.journal || "", doi: r.doi || "", author_keywords: r.author_keywords || "", final_decision: finalDecision(p, r) }));
    return C.toCSV(rows, ["rec_id", "title", "year", "journal", "doi", "author_keywords", "final_decision"]);
  }
  function pythonFigureCode() {
    return [
      '"""LitMap reproducible figures (Python + pandas + matplotlib).',
      'Run: pip install pandas matplotlib   then   python litmap_figures.py  [your_export.csv]',
      'Reads a LitMap CSV export in this folder: litmap_pool.csv, or the project\'s *_screening.csv',
      '(both schemas are supported; pass a path as the first argument to override).',
      '"""',
      'import glob, os, sys',
      'import pandas as pd',
      'import matplotlib',
      'matplotlib.use("Agg")',
      'import matplotlib.pyplot as plt',
      '',
      'def _pick_csv():',
      '    if len(sys.argv) > 1:',
      '        return sys.argv[1]',
      '    if os.path.exists("litmap_pool.csv"):',
      '        return "litmap_pool.csv"',
      '    cands = sorted(glob.glob("*.csv"))',
      '    return cands[0] if cands else "litmap_pool.csv"',
      '',
      'csv_path = _pick_csv()',
      'print("Reading", csv_path)',
      'df = pd.read_csv(csv_path)',
      'if "final_decision" not in df.columns:',
      '    # 结果导出页「导出汇总 CSV」的列是 decision_A / decision_B / arbitration → 推出 final_decision',
      '    a = df["decision_A"].fillna("") if "decision_A" in df.columns else pd.Series([""] * len(df))',
      '    b = df["decision_B"].fillna("") if "decision_B" in df.columns else pd.Series([""] * len(df))',
      '    arb = df["arbitration"].fillna("") if "arbitration" in df.columns else pd.Series([""] * len(df))',
      '    df["final_decision"] = arb.where(arb != "", a.where((b == "") | (b == a), ""))',
      'df["final_decision"] = df["final_decision"].fillna("")',
      'df["year"] = pd.to_numeric(df["year"], errors="coerce")',
      'inc = df[df["final_decision"] == "Include"]',
      '',
      '# 1. Included studies by year',
      'years = inc["year"].dropna().astype(int).value_counts().sort_index()',
      'fig, ax = plt.subplots(figsize=(8, 4))',
      'ax.bar(years.index.astype(str), years.values, color="#e0246f")',
      'ax.set_title("Included studies by year"); ax.set_xlabel("Year"); ax.set_ylabel("Count")',
      'fig.tight_layout(); fig.savefig("fig_year.png", dpi=150); plt.close(fig)',
      '',
      '# 2. Included studies by journal (top 10)',
      'journals = inc["journal"].replace("", "Unspecified").value_counts().head(10)',
      'fig, ax = plt.subplots(figsize=(8, 4))',
      'ax.barh(journals.index[::-1], journals.values[::-1], color="#c9a2ff")',
      'ax.set_title("Included studies by journal"); ax.set_xlabel("Count")',
      'fig.tight_layout(); fig.savefig("fig_journal.png", dpi=150); plt.close(fig)',
      '',
      '# 3. Top author keywords (top 15)',
      'from collections import Counter',
      'kw = Counter()',
      'for s in inc["author_keywords"].fillna(""):',
      '    for k in str(s).split(";"):',
      '        k = k.strip()',
      '        if k: kw[k] += 1',
      'top = kw.most_common(15)',
      'labels = [k for k, _ in top][::-1]',
      'values = [v for _, v in top][::-1]',
      'fig, ax = plt.subplots(figsize=(8, 5))',
      'ax.barh(labels, values, color="#7ef0c4")',
      'ax.set_title("Top author keywords"); ax.set_xlabel("Count")',
      'fig.tight_layout(); fig.savefig("fig_keyword.png", dpi=150); plt.close(fig)',
      '',
      '# 4. Decision distribution (donut)',
      'dec = df["final_decision"].replace("", "Unlabelled").value_counts()',
      'fig, ax = plt.subplots()',
      'ax.pie(dec.values, labels=dec.index, autopct="%1.0f%%", startangle=90,',
      '       colors=["#4f8f72", "#b56576", "#d9a441", "#9aa3b2"])',
      'ax.axis("equal"); ax.set_title("Screening decisions")',
      'fig.savefig("fig_decision.png", dpi=150, bbox_inches="tight"); plt.close(fig)',
      '',
      'print("Figures written: fig_year.png, fig_journal.png, fig_keyword.png, fig_decision.png")',
    ].join("\n");
  }
  function rFigureCode() {
    return [
      '# LitMap reproducible figures (R + ggplot2)',
      '# Run: Rscript litmap_figures.R  [your_export.csv]',
      '# Reads a LitMap CSV export in this folder: litmap_pool.csv or the project\'s *_screening.csv',
      'library(ggplot2)',
      'library(dplyr)',
      'library(tidyr)',
      '',
      'args <- commandArgs(trailingOnly = TRUE)',
      'csv_file <- if (length(args) >= 1) args[1] else if (file.exists("litmap_pool.csv")) "litmap_pool.csv" else {',
      '  fs <- list.files(pattern = "[.]csv$"); if (length(fs)) fs[1] else "litmap_pool.csv"',
      '}',
      'cat("Reading", csv_file, "\\n")',
      'df <- read.csv(csv_file, stringsAsFactors = FALSE)',
      'if (!"final_decision" %in% names(df)) {',
      '  # 结果导出页「导出汇总 CSV」: decision_A / decision_B / arbitration -> final_decision',
      '  a <- if ("decision_A" %in% names(df)) df$decision_A else rep("", nrow(df))',
      '  b <- if ("decision_B" %in% names(df)) df$decision_B else rep("", nrow(df))',
      '  arb <- if ("arbitration" %in% names(df)) df$arbitration else rep("", nrow(df))',
      '  a[is.na(a)] <- ""; b[is.na(b)] <- ""; arb[is.na(arb)] <- ""',
      '  df$final_decision <- ifelse(arb != "", arb, ifelse(b == "" | b == a, a, ""))',
      '}',
      'df$year <- suppressWarnings(as.numeric(df$year))',
      'inc <- df[df$final_decision == "Include", ]',
      '',
      '# 1. Included studies by year',
      'inc %>% filter(!is.na(year)) %>%',
      '  ggplot(aes(x = factor(year))) + geom_bar(fill = "#e0246f") +',
      '  labs(title = "Included studies by year", x = "Year", y = "Count") + theme_minimal()',
      'ggsave("fig_year.png", width = 8, height = 4, dpi = 150)',
      '',
      '# 2. Included studies by journal (top 10)',
      'inc %>% mutate(journal = ifelse(journal == "", "Unspecified", journal)) %>%',
      '  count(journal, sort = TRUE) %>% slice_head(n = 10) %>%',
      '  ggplot(aes(x = reorder(journal, n), y = n)) + geom_col(fill = "#c9a2ff") +',
      '  coord_flip() + labs(title = "Included studies by journal", x = NULL, y = "Count") + theme_minimal()',
      'ggsave("fig_journal.png", width = 8, height = 4, dpi = 150)',
      '',
      '# 3. Top author keywords (top 15)',
      'inc %>% separate_rows(author_keywords, sep = ";") %>%',
      '  mutate(author_keywords = trimws(author_keywords)) %>% filter(author_keywords != "") %>%',
      '  count(author_keywords, sort = TRUE) %>% slice_head(n = 15) %>%',
      '  ggplot(aes(x = reorder(author_keywords, n), y = n)) + geom_col(fill = "#7ef0c4") +',
      '  coord_flip() + labs(title = "Top author keywords", x = NULL, y = "Count") + theme_minimal()',
      'ggsave("fig_keyword.png", width = 8, height = 5, dpi = 150)',
      '',
      '# 4. Decision distribution (donut)',
      'df %>% mutate(final_decision = ifelse(final_decision == "", "Unlabelled", final_decision)) %>%',
      '  count(final_decision) %>%',
      '  ggplot(aes(x = 2, y = n, fill = final_decision)) +',
      '  geom_col(width = 1, color = "white") + coord_polar(theta = "y") + xlim(1, 2.5) +',
      '  scale_fill_manual(values = c(Include = "#4f8f72", Exclude = "#b56576", Unclear = "#d9a441", Unlabelled = "#9aa3b2")) +',
      '  theme_void() + labs(fill = "Decision")',
      'ggsave("fig_decision.png", width = 6, height = 6, dpi = 150)',
      '',
      'cat("Figures written.\\n")',
    ].join("\n");
  }
  function wordReportHtml(p, figs) {
    const d = reportData(p), info = p.importInfo || {};
    const q = (p.query && p.query.question) || "";
    const raw = info.rawCount != null ? info.rawCount : p.records.length;
    const dup = info.duplicates != null ? info.duplicates : 0;
    const n = p.records.length;
    const th = s => '<th style="border:1px solid #aaa;padding:6px;background:#f2f2f2;text-align:left;font-weight:bold">' + esc(s) + '</th>';
    const td = s => '<td style="border:1px solid #aaa;padding:6px;vertical-align:top">' + s + '</td>';
    const table = (head, rows) => '<table cellspacing="0" cellpadding="0" style="border-collapse:collapse;width:100%;margin:8px 0">' +
      '<tr>' + head.map(th).join("") + '</tr>' + rows.map(r => '<tr>' + r.map(td).join("") + '</tr>').join("") + '</table>';
    const h2 = s => '<h2 style="font-size:14pt;color:#333;margin:16px 0 6px;border-bottom:1px solid #ccc;padding-bottom:4px">' + esc(s) + '</h2>';
    const incRows = d.inc.map(r => [esc(String(r.year || "")), esc(r.rec_id), esc(r.title), esc(r.journal || ""), esc(r.doi || ""), esc(r.author_keywords || "")]);
    const excRows = d.exc.map(r => [esc(String(r.year || "")), esc(r.rec_id), esc(r.title), esc(r.doi || ""), esc(exclusionReason(p, r) || "未填写理由")]);
    const sumRows = [["数据库检索", String(raw)], ["去重后（重复 " + dup + "）", String(n)], ["初筛排除", String(d.exc.length)], ["全文评估", String(Math.max(0, n - d.exc.length))], ["最终纳入", String(d.inc.length)], ["存疑", String(d.uncl.length)]];
    const figNames = [["year", "年份分布"], ["journal", "期刊分布"], ["keyword", "作者关键词"], ["decision", "判定分布"]];
    const figImgs = (figs ? figNames.map(f => figs[f[0]] ? '<p style="margin:6px 0"><b>' + f[1] + '</b><br><img src="' + figs[f[0]] + '" style="max-width:100%"></p>' : '').join("") : "");
    return '<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word" xmlns="http://www.w3.org/TR/REC-html40">' +
      '<head><meta charset="utf-8"><title>' + esc(p.name) + '</title></head>' +
      '<body style="font-family:Calibri,Arial,sans-serif;font-size:11pt;color:#111">' +
      '<h1 style="font-size:18pt;margin:0 0 4px">' + esc(p.name) + ' · 系统综述报告</h1>' +
      '<p style="color:#666;margin:0 0 14px">由 LitMap 生成 · ' + esc(new Date().toISOString().slice(0, 10)) + ' · 最终纳入 ' + d.inc.length + ' 篇</p>' +
      (q ? h2("研究问题") + '<p>' + esc(q) + '</p>' : '') +
      (p.criteria && (p.criteria.inclusion || p.criteria.exclusion) ? h2("筛选标准") +
        (p.criteria.inclusion ? '<p><b>纳入：</b>' + esc(p.criteria.inclusion) + '</p>' : '') +
        (p.criteria.exclusion ? '<p><b>排除：</b>' + esc(p.criteria.exclusion) + '</p>' : '') : '') +
      h2("1. PRISMA 流程") + table(["阶段", "说明", "数量"], [
        ["识别", "数据库检索", String(raw)], ["筛选", "去重后（重复 " + dup + "）", String(n)],
        ["筛选", "初筛排除", String(d.exc.length)], ["纳入评估", "全文评估", String(Math.max(0, n - d.exc.length))],
        ["纳入", "最终纳入研究", String(d.inc.length)],
      ]) +
      h2("2. 筛选结果总览") + table(["指标", "数值"], sumRows) +
      h2("3. 纳入研究特征表") + (d.inc.length ? table(["年份", "ID", "标题", "期刊", "DOI", "关键词"], incRows) : '<p>暂无纳入研究。</p>') +
      h2("4. 排除研究表") + (d.exc.length ? table(["年份", "ID", "标题", "DOI", "排除理由"], excRows) : '<p>暂无排除记录。</p>') +
      (figImgs ? h2("5. 图表") + figImgs : '') +
      h2("6. 图表复现") + '<p>图表可用随附的 <code>litmap_pool.csv</code> 配合 <code>litmap_figures.py</code>（Python）或 <code>litmap_figures.R</code>（R）复现。</p>' +
      '</body></html>';
  }
  function downloadWordReport(p) {
    let figs = {};
    try {
      Object.keys(figCharts).forEach(k => {
        try { figs[k] = figCharts[k].getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#ffffff" }); } catch (e) { /* ignore */ }
      });
    } catch (e) { figs = {}; }
    download((p.name || "litmap") + "_report.doc", wordReportHtml(p, figs), "application/msword");
    toast("已导出 Word 报告");
  }
  function exportReportCard(p) {
    return '<div class="card"><h2>导出报告 <span class="pill Include">Word · 代码 · 数据</span></h2>' +
      '<p class="muted">导出专业 Word 报告，或下载图表复现代码（Python / R）与数据 CSV，便于复现。</p>' +
      '<div class="row tight"><button class="primary" id="btnExportWord">导出 Word 报告 (.doc)</button>' +
      '<button id="btnExportCsv">导出数据 CSV</button></div>' +
      '<div class="row tight" style="margin-top:8px"><button class="primary" id="btnExportPy">图表代码 Python (.py)</button>' +
      '<button class="primary" id="btnExportR">图表代码 R (.R)</button></div></div>';
  }
  function figureChartsPanel(p) {
    return '<div class="card"><h2>图表 <span class="pill none">本地渲染 · 可导出 PNG</span></h2>' +
      '<p class="muted">年份 / 期刊 / 关键词 / 判定分布。PNG 为屏幕导出；出版级图片建议用上方 Python / R 复现代码生成。</p>' +
      '<div class="row tight" style="margin:8px 0">' +
      '<button class="btn-sm" data-figpng="year">年份 PNG</button>' +
      '<button class="btn-sm" data-figpng="journal">期刊 PNG</button>' +
      '<button class="btn-sm" data-figpng="keyword">关键词 PNG</button>' +
      '<button class="btn-sm" data-figpng="decision">判定 PNG</button></div>' +
      '<div class="grid-2">' +
      '<div class="figure-box"><h3>年份分布 <button type="button" class="btn-sm" data-figexpand="year">展开 ↗</button></h3><div id="figYear" style="height:240px;width:100%"></div></div>' +
      '<div class="figure-box"><h3>期刊分布（Top 10） <button type="button" class="btn-sm" data-figexpand="journal">展开 ↗</button></h3><div id="figJournal" style="height:240px;width:100%"></div></div>' +
      '<div class="figure-box"><h3>作者关键词（Top 15） <button type="button" class="btn-sm" data-figexpand="keyword">展开 ↗</button></h3><div id="figKeyword" style="height:240px;width:100%"></div></div>' +
      '<div class="figure-box"><h3>判定分布 <button type="button" class="btn-sm" data-figexpand="decision">展开 ↗</button></h3><div id="figDecision" style="height:240px;width:100%"></div></div>' +
      '</div></div>';
  }
  const figCharts = {};
  function _figBar(labels, values, color, ink) {
    const c = ink || "#333";
    return { tooltip: { trigger: "axis" }, grid: { left: 6, right: 28, top: 8, bottom: 8, containLabel: true },
      xAxis: { type: "value", minInterval: 1, axisLabel: { color: c } },
      yAxis: { type: "category", data: labels, axisLabel: { fontSize: 11, color: c } },
      series: [{ type: "bar", data: values, itemStyle: { color: color }, label: { show: true, position: "right", color: c } }] };
  }
  function drawFigureCharts() {
    if (state.page !== "map" || !window.echarts || !state.project) return;
    const p = state.project, d = reportData(p);
    const mk = id => { const el = $(id); if (!el) return null; const c = window.echarts.init(el); mapCharts.push(c); return c; };
    const ink = cssVar("--ink") || "#333", bg = cssVar("--surface") || "#ffffff";
    const base = { textStyle: { color: ink }, backgroundColor: bg };
    const cYear = mk("figYear");
    if (cYear) {
      figCharts.year = cYear;
      const ys = Object.keys(d.years).sort();
      cYear.setOption(Object.assign({}, base, { tooltip: { trigger: "axis" }, grid: { left: 40, right: 16, top: 24, bottom: 20 },
        xAxis: { type: "category", data: ys, axisLabel: { color: ink } }, yAxis: { type: "value", minInterval: 1, axisLabel: { color: ink } },
        series: [{ type: "bar", data: ys.map(y => d.years[y]), itemStyle: { color: "#e0246f" } }] }));
    }
    const cJ = mk("figJournal");
    if (cJ) {
      figCharts.journal = cJ;
      const js = Object.entries(d.journals).sort((a, b) => b[1] - a[1]).slice(0, 10).reverse();
      cJ.setOption(Object.assign({}, base, _figBar(js.map(x => x[0]), js.map(x => x[1]), "#c9a2ff", ink)));
    }
    const cK = mk("figKeyword");
    if (cK) {
      figCharts.keyword = cK;
      const ks = Object.entries(d.keywords).sort((a, b) => b[1] - a[1]).slice(0, 15).reverse();
      cK.setOption(Object.assign({}, base, _figBar(ks.map(x => x[0]), ks.map(x => x[1]), "#7ef0c4", ink)));
    }
    const cD = mk("figDecision");
    if (cD) {
      figCharts.decision = cD;
      cD.setOption(Object.assign({}, base, { tooltip: { trigger: "item" }, legend: { bottom: 0, textStyle: { color: ink } },
        series: [{ type: "pie", radius: ["42%", "68%"], center: ["50%", "44%"],
          data: [{ name: "纳入", value: d.inc.length, itemStyle: { color: "#4f8f72" } },
            { name: "排除", value: d.exc.length, itemStyle: { color: "#b56576" } },
            { name: "存疑", value: d.uncl.length, itemStyle: { color: "#d9a441" } }],
          label: { color: ink } }] }));
    }
  }
  function exportFigPng(key) {
    const c = figCharts[key];
    if (!c) return banner("图表尚未渲染，请先打开文献地图页。", "error");
    try {
      const url = c.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#ffffff" });
      const a = document.createElement("a"); a.href = url; a.download = "litmap_fig_" + key + ".png"; a.click();
      toast("已导出 PNG");
    } catch (e) { banner("导出 PNG 失败。", "error"); }
  }
  /* ---------- thematic map: deterministic semantic clustering + model naming ---------- */
  function tokenizeText(s) {
    return String(s || "").toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]+/g, " ").split(/\s+/).filter(w => w.length > 1);
  }
  function clusterStudies(records, k) {
    const N = records.length;
    if (!N) return { labels: [], centers: [], reps: [] };
    const docs = records.map(r => tokenizeText((r.title || "") + " " + (r.abstract || "") + " " + (r.author_keywords || "")));
    const df = {};
    docs.forEach(t => Array.from(new Set(t)).forEach(w => { df[w] = (df[w] || 0) + 1; }));
    const vectors = docs.map(t => {
      const tf = {};
      t.forEach(w => { tf[w] = (tf[w] || 0) + 1; });
      const v = {};
      Object.keys(tf).forEach(w => { v[w] = tf[w] * (Math.log((N + 1) / (df[w] + 1)) + 1); });
      return v;
    });
    const sim = (a, b) => {
      let dot = 0, na = 0, nb = 0;
      for (const w in a) { dot += a[w] * (b[w] || 0); na += a[w] * a[w]; }
      for (const w in b) nb += b[w] * b[w];
      return na && nb ? dot / Math.sqrt(na * nb) : 0;
    };
    const kk = Math.max(1, Math.min(k || 4, N));
    const centers = [];
    const total = vectors.map(a => vectors.reduce((s, b) => s + sim(a, b), 0));
    centers.push(total.indexOf(Math.max(...total)));
    while (centers.length < kk) {
      let best = -1, bestScore = Infinity;
      for (let i = 0; i < N; i++) {
        if (centers.indexOf(i) >= 0) continue;
        const score = centers.reduce((s, c) => s + sim(vectors[i], vectors[c]), 0);
        if (score < bestScore) { bestScore = score; best = i; }
      }
      centers.push(best);
    }
    const labels = vectors.map(a => {
      let bi = 0, bs = -Infinity;
      centers.forEach((c, j) => { const s = sim(a, vectors[c]); if (s > bs) { bs = s; bi = j; } });
      return bi;
    });
    const reps = [];
    for (let ci = 0; ci < centers.length; ci++) {
      const c = centers[ci];
      const members = records.map((_, i) => i).filter(i => labels[i] === ci);
      reps.push(members.map(i => ({ i, s: sim(vectors[i], vectors[c]) })).sort((a, b) => b.s - a.s).slice(0, 3).map(x => x.i));
    }
    return { labels, centers, reps };
  }
  let themeState = null;
  function themeStoreKey(id) { return "litmap_theme_" + id; }
  function saveTheme() {
    if (!themeState) return;
    try { localStorage.setItem(themeStoreKey(themeState.projectId), JSON.stringify({ k: themeState.k, groups: themeState.groups, reps: themeState.reps })); } catch (e) { /* ignore */ }
  }
  function loadTheme(id) { try { const raw = localStorage.getItem(themeStoreKey(id)); return raw ? JSON.parse(raw) : null; } catch (e) { return null; } }
  function themeKDefault(p) { const n = p.records.filter(r => finalDecision(p, r) === "Include").length; return Math.max(2, Math.min(6, Math.round(Math.sqrt(n || 1)))); }
  function computeTheme(p, k) {
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    const { labels, centers, reps } = clusterStudies(inc, k);
    const groups = [];
    const repMap = {};
    for (let i = 0; i < centers.length; i++) {
      const members = inc.map((_, j) => j).filter(j => labels[j] === i).map(j => inc[j]);
      if (!members.length) continue;
      const kw = {};
      members.forEach(r => (r.author_keywords || "").split(/[;,，/]+/).map(s => s.trim()).filter(Boolean).forEach(w => { kw[w] = (kw[w] || 0) + 1; }));
      const top = Object.entries(kw).sort((a, b) => b[1] - a[1]).slice(0, 2).map(x => x[0]);
      const gid = "g" + i;
      groups.push({ id: gid, name: top.join(" · ") || ("主题 " + (i + 1)), color: HL[i % HL.length], recordIds: members.map(r => r.rec_id) });
      repMap[gid] = (reps[i] || []).map(j => inc[j].rec_id);
    }
    return { k, groups, reps: repMap, selectedGroup: null, selectedStudy: null, view: "map", renaming: null, mergePick: null };
  }
  function ensureTheme(p) {
    if (themeState && themeState.projectId === p.id && themeState.groups) return themeState;
    const saved = loadTheme(p.id);
    if (saved && saved.groups && saved.groups.length) {
      themeState = Object.assign({ projectId: p.id, selectedGroup: null, selectedStudy: null, view: "map", renaming: null, mergePick: null }, saved);
    } else {
      themeState = computeTheme(p, themeKDefault(p));
      themeState.projectId = p.id;
      saveTheme();
    }
    return themeState;
  }
  function themeMapHtml(t, inc) {
    const recById = Object.fromEntries(inc.map(r => [r.rec_id, r]));
    const yrs = inc.map(r => r.year).filter(y => y != null);
    const minY = yrs.length ? Math.min(...yrs) : 0, maxY = yrs.length ? Math.max(...yrs) : 1;
    const span = (maxY - minY) || 1;
    const bands = t.groups.map(g => {
      const members = g.recordIds.map(id => recById[id]).filter(Boolean);
      const dots = members.map(r => {
        const y = r.year != null ? r.year : minY;
        const left = Math.max(0, Math.min(98, (y - minY) / span * 98));
        return '<button type="button" class="theme-dot' + (t.selectedStudy === r.rec_id ? " sel" : "") + '" style="left:' + left.toFixed(1) + '%;background:' + g.color + '" data-theme-dot="' + esc(r.rec_id) + '" title="' + esc(r.rec_id + ' · ' + r.title) + '"></button>';
      }).join("");
      return '<div class="theme-band' + (t.mergePick === g.id ? " merging" : "") + '" data-band="' + esc(g.id) + '">' +
        '<div class="theme-band-head"><span class="theme-swatch" style="background:' + g.color + '"></span>' +
        (t.renaming === g.id
          ? '<input type="text" id="themeRename" value="' + esc(g.name) + '" aria-label="分组名称">'
          : '<button type="button" class="theme-band-name" data-rename-group="' + esc(g.id) + '" title="点击改名">' + esc(g.name) + '</button>') +
        ' <span class="muted">' + members.length + ' 篇</span>' +
        '<button type="button" class="btn-sm" data-pick-merge="' + esc(g.id) + '">合并</button></div>' +
        '<div class="theme-band-row">' + dots + '</div></div>';
    }).join("");
    const ticks = Array.from(new Set([minY, Math.round((minY + maxY) / 2), maxY]));
    return '<div class="theme-scatter">' + bands + '<div class="theme-axis">' + ticks.map(y => '<span>' + y + '</span>').join("") + '</div></div>';
  }
  function themeListHtml(t, inc) {
    const recById = Object.fromEntries(inc.map(r => [r.rec_id, r]));
    return t.groups.map(g => '<div class="theme-list-group"><div class="theme-list-head"><span class="theme-swatch" style="background:' + g.color + '"></span><b>' + esc(g.name) + '</b> <span class="muted">' + g.recordIds.length + ' 篇</span></div>' +
      '<ul>' + g.recordIds.map(id => { const r = recById[id]; return r ? '<li>' + esc(r.rec_id) + ' · ' + esc(r.year || "n.d.") + ' · ' + esc(r.title) + ' ' + doiLink(r) + '</li>' : ''; }).join("") + '</ul></div>').join("");
  }
  function themeDetailHtml(t, inc) {
    const g = t.groups.find(x => x.id === t.selectedGroup);
    if (!g) return "";
    const recById = Object.fromEntries(inc.map(r => [r.rec_id, r]));
    const repIds = (t.reps && t.reps[g.id]) || g.recordIds.slice(0, 3);
    const reps = repIds.map(id => recById[id]).filter(Boolean);
    const members = g.recordIds.map(id => recById[id]).filter(Boolean);
    const moveOpts = t.groups.map(x => '<option value="' + esc(x.id) + '"' + (x.id === g.id ? " selected" : "") + '>' + esc(x.name) + '</option>').join("");
    return '<div class="theme-detail"><h3>分组「' + esc(g.name) + '」· 代表文献与原文证据</h3>' +
      (reps.length ? reps.map(r =>
        '<div class="theme-ev"><div><b>' + esc(r.title) + '</b> <span class="muted">' + esc(r.rec_id) + ' · ' + esc(r.year || "n.d.") + ' · ' + esc(r.journal || "") + '</span> ' + doiLink(r) + '</div>' +
        '<blockquote>' + esc((r.abstract || "").slice(0, 220) + ((r.abstract || "").length > 220 ? "…" : "")) + '</blockquote>' +
        (r.author_keywords ? '<div class="muted">作者关键词：' + esc(r.author_keywords) + '</div>' : '') + '</div>').join("")
        : '<div class="empty">该分组暂无文献。</div>') +
      '<div style="margin-top:10px"><label class="muted">移动文献到分组：</label>' +
      '<select data-move-study="' + esc(g.id) + '"><option value="">选择要移动的文献…</option>' +
      members.map(r => '<option value="' + esc(r.rec_id) + '">' + esc(r.rec_id) + ' · ' + esc(r.title.slice(0, 30)) + '</option>').join("") + '</select>' +
      '<select id="themeMoveTarget" style="margin-left:6px">' + moveOpts + '</select>' +
      '<button class="btn-sm" data-do-move="' + esc(g.id) + '">移动</button></div></div>';
  }
  function thematicPanel(p) {
    const t = ensureTheme(p);
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    if (!inc.length) return '<div class="card"><h2>主题地图</h2><div class="empty">尚无纳入文献，无法聚类。</div></div>';
    const modelNamed = !!(t.groups && t.groups.some(g => g.modelNamed));
    return '<div class="card"><h2>主题地图 <span class="pill ' + (modelNamed ? 'Include' : 'none') + '">' + (modelNamed ? '分组命名由模型生成' : '由确定性算法聚类') + '</span></h2>' +
      '<p class="muted">按标题/摘要/关键词语义聚类（确定性 TF-IDF），横向为年份。点击文献点看代表文献与原文证据；分组可改名、合并、移动文献。</p>' +
      '<div class="row tight" style="margin:8px 0;flex-wrap:wrap">' +
      '<label class="muted">组数 <input type="number" id="themeK" value="' + (t.k || 4) + '" min="2" max="8" style="width:54px"></label>' +
      '<button class="btn-sm" id="btnThemeCluster">重新聚类</button>' +
      '<button class="btn-sm" id="btnThemeView">' + (t.view === "map" ? "列表视图" : "地图视图") + '</button>' +
      (state.backend && API.auth() ? '<button class="btn-sm" id="btnThemeName">用模型命名分组</button>' : '') +
      '</div>' +
      (t.view === "map" ? themeMapHtml(t, inc) : themeListHtml(t, inc)) +
      themeDetailHtml(t, inc) + '</div>';
  }
  /* ---------- 地图页：把每个面板折成手风琴（<details>） ---------- */
  function enhanceMapPanels() {
    const box = $("content");
    if (!box) return;
    const kids = Array.from(box.children).filter(el => el.classList.contains("card") || el.classList.contains("atlas"));
    if (!kids.length) return;
    if (!state.accOpen) state.accOpen = {};
    let accN = 0;
    const tocItems = [];
    kids.forEach((el, idx) => {
      const h = el.querySelector("h2");
      if (!h) return;
      accN++;
      const rawHtml = h.innerHTML;
      const titleText = (h.textContent || "").replace(/\s+/g, " ").trim();
      const key = "p" + accN + ":" + titleText.slice(0, 24);
      const det = document.createElement("details");
      det.className = "acc";
      det.dataset.acc = key;
      const defOpen = /总览|主题地图|研究方向|交互式/.test(titleText);
      det.open = state.accOpen[key] == null ? defOpen : !!state.accOpen[key];
      det.id = "map-sec-" + accN;
      const hc = h.cloneNode(true); hc.querySelectorAll(".pill").forEach(p => p.remove());
      tocItems.push({ id: det.id, label: (hc.textContent || "").replace(/\s+/g, " ").trim() });
      const sum = document.createElement("summary");
      sum.innerHTML = '<span class="acc-num">' + String(accN).padStart(2, "0") + '</span>' +
        '<span class="acc-head">' + rawHtml.replace(/^\s*[①②③④⑤⑥⑦⑧⑨⑩]\s*/, "") + '</span>' +
        '<span class="acc-chev" aria-hidden="true"></span>';
      det.appendChild(sum);
      el.parentNode.insertBefore(det, el);
      det.appendChild(el);
      el.classList.add("acc-card");
      h.classList.add("acc-orig-h2");
    });

    const oldToc = box.querySelector(".map-toc");
    if (oldToc) oldToc.remove();
    const toc = document.createElement("nav");
    toc.className = "map-toc";
    toc.setAttribute("aria-label", "文献地图目录");
    toc.innerHTML = '<div class="map-toc-head"><b>文献地图 · 目录</b><span class="muted">从总览读到方向，点一项目录直接展开</span></div>' +
      '<div class="map-toc-list">' + tocItems.map((t, i) =>
        '<button type="button" data-mapjump="' + t.id + '"><span class="acc-num">' + String(i + 1).padStart(2, "0") + '</span>' + esc(t.label) + '</button>').join("") + '</div>';
    box.insertBefore(toc, box.firstChild);

    if (!document.body.dataset.maptoc) {
      document.body.dataset.maptoc = "1";
      document.addEventListener("click", e => {
        const b = e.target.closest("[data-mapjump]");
        if (!b) return;
        const d = document.getElementById(b.dataset.mapjump);
        if (!d) return;
        d.open = true;
        d.scrollIntoView({ behavior: "smooth", block: "start" });
        if (state.accOpen && d.dataset.acc) state.accOpen[d.dataset.acc] = true;
      });
    }
  }
  function overviewPanel(p) {
    const info = p.importInfo || {};
    const raw = info.rawCount != null ? info.rawCount : p.records.length;
    const dup = info.duplicates != null ? info.duplicates : 0;
    const n = p.records.length;
    const inc = p.records.filter(r => finalDecision(p, r) === "Include");
    const exc = p.records.filter(r => finalDecision(p, r) === "Exclude");
    const uncl = p.records.filter(r => finalDecision(p, r) === "Unclear");
    const decided = inc.length + exc.length + uncl.length;
    const pending = Math.max(0, n - decided);
    const rep = C.agreementReport(p.labels.A, p.labels.B, p.records);
    const showKappa = !isSolo(p) && collab.revealed;
    const box = (label, num, sub) => '<div class="prisma-box"><b>' + num + '</b><span>' + label + '</span>' + (sub ? '<em>' + sub + '</em>' : '') + '</div>';
    return '<div class="card"><h2>总览 <span class="pill none">自动统计</span></h2>' +
      '<div class="ov-hero">' +
        '<div class="ov-num"><b>' + inc.length + '</b><span>最终纳入</span></div>' +
        '<div class="ov-num"><b>' + decided + '<i> / ' + n + '</i></b><span>已筛选</span></div>' +
        '<div class="ov-num"><b>' + pending + '</b><span>待筛选</span></div>' +
      '</div>' +
      '<div class="ov-sub">排除 ' + exc.length + ' · 存疑 ' + uncl.length +
        (showKappa ? ' · <button class="btn-sm" data-page="validate">一致率 ' + fmt(rep.agreement) + ' · Kappa ' + kf(rep.kappa3) + ' → 复核分歧</button>' : '') + '</div>' +
      '<h3 class="ov-h">PRISMA 流程</h3>' +
      '<div class="prisma-flow">' +
        '<div class="prisma-col"><h3>识别</h3>' + box('数据库检索', raw) + box('其他来源', 0) + '</div>' +
        '<div class="prisma-col"><h3>去重</h3>' + box('去重后进入筛选', n, '剔除重复 ' + dup) + '</div>' +
        '<div class="prisma-col"><h3>筛选</h3>' + box('已判断', decided, '待判断 ' + pending) + box('排除', exc.length) + box('存疑', uncl.length) + '</div>' +
        '<div class="prisma-col"><h3>纳入</h3>' + box('最终纳入研究', inc.length) + '</div>' +
      '</div>' + prismaChecklist() + '</div>';
  }
  const FIG_PAGES = {
    year: { title: "年份分布", hint: "点一根柱子，看那一年的纳入文献" },
    journal: { title: "期刊分布（Top 10）", hint: "点一本期刊，看它的文献" },
    keyword: { title: "作者关键词（Top 15）", hint: "点一个关键词，看含它的文献" },
    decision: { title: "判定分布", hint: "点一块，看那一类文献" }
  };
  function figPickRecords(p, key, pick) {
    const d = reportData(p);
    if (key === "year") return d.inc.filter(r => String(r.year == null ? "" : r.year) === pick);
    if (key === "journal") return d.inc.filter(r => ((r.journal || "").trim() || "未标注") === pick);
    if (key === "keyword") return d.inc.filter(r => (r.author_keywords || "").split(/[;,，/]+/).map(s => s.trim()).includes(pick));
    if (key === "decision") return pick === "纳入" ? d.inc : pick === "排除" ? d.exc : pick === "存疑" ? d.uncl : [];
    return [];
  }
  function figPageList(p, key, pick) {
    if (!pick) return '<div class="muted">上面点一项，这里会列出对应的文献。</div>';
    const rs = figPickRecords(p, key, pick);
    return '<div class="row tight"><b>' + esc(pick) + '</b><span class="muted">' + rs.length + ' 篇</span></div>' +
      (rs.length ? '<ul class="fig-pick-list">' + rs.map(r => '<li><span class="muted">' + esc(r.year || "n.d.") + '</span> · ' + esc(r.title || "") +
        '<div class="muted">' + esc(r.journal || "") + ' ' + (r.doi ? doiLink(r) : "") + '</div></li>').join("") + '</ul>'
        : '<div class="empty">这一项下没有文献。</div>');
  }
  function figPageHtml(p) {
    const key = FIG_PAGES[state.figPage] ? state.figPage : "year";
    const meta = FIG_PAGES[key];
    return '<div class="card fig-page"><div class="row tight" style="justify-content:space-between">' +
      '<button class="btn-sm" data-figback="1">← 返回图表</button><span class="muted">04 图表 · 展开</span></div>' +
      '<h2>' + meta.title + '</h2><p class="muted">' + meta.hint + '</p>' +
      '<div id="figPageChart" style="height:460px;width:100%"></div>' +
      figPageList(p, key, state.figPick) + '</div>';
  }
  function drawFigPage() {
    if (state.page !== "map" || !state.figPage || !window.echarts || !state.project) return;
    const el = $("figPageChart"); if (!el) return;
    const p = state.project, d = reportData(p);
    const ink = cssVar("--ink") || "#333", bg = cssVar("--surface") || "#ffffff";
    const accent = cssVar("--accent") || "#A3B14E";
    const base = { textStyle: { color: ink }, backgroundColor: bg };
    const chart = window.echarts.init(el); mapCharts.push(chart);
    if (state.figPage === "year") {
      const ys = Object.keys(d.years).sort();
      chart.setOption(Object.assign({}, base, { tooltip: { trigger: "axis" },
        grid: { left: 40, right: 16, top: 24, bottom: 20 },
        xAxis: { type: "category", data: ys, axisLabel: { color: ink } },
        yAxis: { type: "value", minInterval: 1, axisLabel: { color: ink } },
        series: [{ type: "bar", data: ys.map(y => d.years[y]), itemStyle: { color: accent }, label: { show: true, position: "top", color: ink } }] }));
    } else if (state.figPage === "journal") {
      const js = Object.entries(d.journals).sort((a, b) => b[1] - a[1]).slice(0, 10).reverse();
      chart.setOption(Object.assign({}, base, _figBar(js.map(x => x[0]), js.map(x => x[1]), accent, ink)));
    } else if (state.figPage === "keyword") {
      const ks = Object.entries(d.keywords).sort((a, b) => b[1] - a[1]).slice(0, 15).reverse();
      chart.setOption(Object.assign({}, base, _figBar(ks.map(x => x[0]), ks.map(x => x[1]), accent, ink)));
    } else {
      chart.setOption(Object.assign({}, base, { tooltip: { trigger: "item" }, legend: { bottom: 0, textStyle: { color: ink } },
        series: [{ type: "pie", radius: ["42%", "68%"], center: ["50%", "44%"],
          data: [{ name: "纳入", value: d.inc.length, itemStyle: { color: "#4f8f72" } },
            { name: "排除", value: d.exc.length, itemStyle: { color: "#b56576" } },
            { name: "存疑", value: d.uncl.length, itemStyle: { color: "#d9a441" } }],
          label: { color: ink } }] }));
    }
    chart.on("click", params => { state.figPick = String(params.name); render(); });
  }
  function viewMap() {
    const p = state.project;
    if (collab.active && !collab.revealed) {
      return '<div class="card"><div class="empty">尚未揭盲，文献地图将在揭盲后显示双人筛选结果。</div></div>';
    }
    const rep = C.agreementReport(p.labels.A, p.labels.B, p.records);
    const finalDec = r => finalDecision(p, r);
    const inc = p.records.filter(r => finalDec(r) === "Include");
    const years = {};
    inc.forEach(r => { if (r.year) years[r.year] = (years[r.year] || 0) + 1; });
    const yKeys = Object.keys(years).sort();
    const maxY = Math.max(1, ...Object.values(years));
    const kwCount = {};
    inc.forEach(r => C.matchedKeywords((r.title || "") + " " + (r.abstract || ""), p.criteria.keywords || [])
      .forEach(k => { kwCount[k] = (kwCount[k] || 0) + 1; }));
    const topKw = Object.entries(kwCount).sort((a, b) => b[1] - a[1]).slice(0, 8);
    const fp = p.importInfo ? p.importInfo.fingerprint : C.poolFingerprint(p.records);
    const list = y => inc.filter(r => String(r.year) === y).map(r => '<li>' + esc(r.title) + ' <span style="font-size:11px">' + doiLink(r) + '</span><div class="muted">' + esc(r.journal || "") + '</div></li>').join("");
    const stat = (t, n) => '<dt class="muted">' + t + '</dt><dd>' + n + '</dd>';
    if (state.figPage) return figPageHtml(p);
    return overviewPanel(p) + studyTablePanel(p) + excludedTablePanel(p) + figureChartsPanel(p) + thematicPanel(p) +
      discoverySection() + exportReportCard(p);
  }

  /* ---------- Phase 2B-2: interactive map + DOI-verified direction report (initiator, after reveal) ---------- */
  let mapCharts = [];
  function disposeMapCharts() {
    mapCharts.forEach(c => { try { c.dispose(); } catch (e) { /* ignore */ } });
    mapCharts = [];
    Object.keys(figCharts).forEach(k => { delete figCharts[k]; });
  }
  function resetDiscoveryState() { state.mapData = null; state.mapDataSig = null; state.mapDataStale = false; state.discoveryReport = null; state.reviewHints = null; themeState = null; }
  function reportHtml(rep) {
    const m = rep.metrics || {};
    const dirs = rep.directions || [];
    const busy = /too many|rate limit|429/i.test(rep.fallbackReason || "");
    const noDoi = Array.from(new Set((rep.trace || []).flatMap(tr => (tr.issues || []).map(s => (/missing_doi\)?: record_id=(\w+)/.exec(s) || [])[1]).filter(Boolean))));
    const failed = !dirs.length && rep.source !== "llm";
    const why = busy ? "AI 请求太频繁了，等一两分钟再点「重新生成」。" : (rep.fallbackReason || "这次没有调用到模型。");
    return (failed ? '<div class="banner error" style="margin:10px 0 0"><b>这次没有生成出报告。</b><br>' + esc(why) +
        (noDoi.length ? '<br>另外，' + esc(noDoi.join("、")) + ' 没有 DOI，引用它的方向没通过校验。' : '') + '</div>' : '') +
      (rep.partial ? '<div class="banner error" style="margin:10px 0 0">' + esc(rep.partialReason || "模型输出部分未通过校验，已保留通过校验的方向。") + '</div>' : '') +
      '<div class="kv"' + (failed ? ' hidden' : '') + '>纳入文献 ' + esc(String(rep.included_count || 0)) + ' 条 · 提出方向 ' + esc(String(m.proposed || 0)) +
      ' · 通过校验 ' + esc(String(m.verified || 0)) + ' · 已剔除 ' + esc(String(m.rejected || 0)) +
      ' · DOI 校验通过率 <b>' + esc(String(m.verified_rate_pct || 0)) + '%</b> · 幻觉率 ' + esc(String(m.hallucination_rate_pct || 0)) + '%' +
      ' · 尝试 ' + esc(String(m.attempts || 0)) + ' 次 · 自纠 ' + (m.corrected ? "是" : "否") + '</div>' +
      (!failed && rep.fallbackReason ? '<div class="banner error" style="margin:10px 0 0">' + esc(rep.fallbackReason) + '</div>' : "") +
      (rep.summary ? '<h3>总体概览</h3><p>' + esc(rep.summary) + '</p>' : "") +
      (dirs.length
        ? dirs.map((d, i) => '<div class="card" style="margin:10px 0;padding:12px 14px"><h3>' + (i + 1) + '. ' + esc(d.title || "") + ' ' + AI_PILL + '</h3>' +
            (d.focus ? '<div><b>聚焦问题：</b>' + esc(d.focus) + '</div>' : '') +
            '<div><b>研究缺口：</b>' + esc(d.gap || "") + '</div>' +
            (d.evidence_span ? '<div class="muted"><b>证据跨度：</b>' + esc(d.evidence_span) + '</div>' : '') +
            (d.next_step ? '<div><b>下一步：</b>' + esc(d.next_step) + '</div>' : '') +
            (d.rationale ? '<div class="muted"><b>依据：</b>' + esc(d.rationale) + '</div>' : "") +
            (d.suggested_query ? '<div class="hint">建议检索式：<code>' + esc(d.suggested_query) + '</code></div>' : "") +
            '<div><b>证据回执（已校验）</b>' + (d.evidence || []).map(ev =>
              '<div class="hint"><code>' + esc(ev.record_id) + '</code> · DOI: <a href="https://doi.org/' + esc(ev.doi) + '" target="_blank" rel="noopener noreferrer">' + esc(ev.doi) + '</a><br>“' + esc(ev.quote) + '”</div>').join("") + '</div></div>').join("")
        : failed ? '' : '<div class="empty">没有通过 DOI / 引文校验的研究方向。</div>') +
      ((rep.trace && rep.trace.length) ? '<details class="adv"><summary>技术详情</summary><ul class="muted">' + rep.trace.map(tr =>
        '<li>第 ' + esc(String(tr.iteration)) + ' 轮 · ' + (tr.stage === "call" ? "模型调用" : "确定性校验") + ' · ' + (tr.accepted ? "通过" : "未通过") +
        (tr.issues && tr.issues.length ? '：' + esc(tr.issues.slice(0, 3).join("；")) : "") + '</li>').join("") + '</ul></details>' : "") +
      '<div class="row tight" style="margin-top:10px"><button class="primary" id="btnDiscover">重新生成方向报告</button>' +
      (dirs.length ? '<button id="btnDownloadReport">导出方向报告 JSON</button>' : "") + '</div>';
  }
  function reviewHintsSection() {
    if (!(collab.active && collab.solo && collab.role === "A")) return "";
    const rep = state.reviewHints;
    const recById = Object.fromEntries((state.project ? state.project.records : []).map(r => [r.rec_id, r]));
    const body = !rep
      ? '<button class="primary" id="btnReviewHints">生成复核提醒</button>'
      : (rep.source === "offline"
        ? '<div class="banner error" style="margin:10px 0 0">' + esc(rep.message || rep.fallbackReason || "离线模式：未生成复核提醒") + '</div>' +
          (rep.fallbackReason && rep.fallbackReason !== rep.message ? '<div class="muted">' + esc(rep.fallbackReason) + '</div>' : '') +
          '<div class="row tight" style="margin-top:10px"><button class="primary" id="btnReviewHints">重试生成</button></div>'
        : (rep.hints && rep.hints.length
          ? '<ul class="review-hints">' + rep.hints.map(h => {
              const r = recById[h.rec_id];
              return '<li><div><code>' + esc(h.rec_id) + '</code> ' + esc(r ? r.title : "") + ' ' + doiLink(r) + '</div>' +
                '<div class="muted">' + esc(h.reason) + '</div>' +
                '<button class="btn-sm" data-review-rec="' + esc(h.rec_id) + '">去复核</button></li>';
            }).join("") + '</ul>' +
            '<div class="row tight" style="margin-top:10px"><button class="primary" id="btnReviewHints">重新生成</button></div>'
          : '<div class="empty">没有需要提醒的条目。</div>' +
            '<div class="row tight" style="margin-top:10px"><button class="primary" id="btnReviewHints">重新生成</button></div>'));
    return '<div class="card"><h2>AI 复核提醒 <span class="pill none">仅提示 · 不判定</span>' + (rep && rep.source === "llm" ? ' ' + AI_PILL : '') + '</h2>' +
      '<p class="muted">仅提示可能值得再看一眼的条目，不会自动判定纳入/排除、不改变你的标签，也不计算人机一致率。</p>' +
      body + '</div>';
  }
  function centralityHtml(data) {
    const rows = (data.centrality || []).slice(0, 12);
    if (!rows.length) return "";
    return '<h3>关键词中心性 <span class="muted" style="font-weight:400;font-size:12px">degree 连接度 · betweenness 桥接度 · 描述性统计，小样本仅供参考</span></h3>' +
      '<div class="table-scroll"><table><tr><th>#</th><th>关键词</th><th>degree</th><th>betweenness</th></tr>' +
      rows.map(r => '<tr><td>' + esc(String(r.rank)) + '</td><td>' + esc(r.keyword) + '</td><td>' + esc(String(r.degree)) +
        '</td><td>' + (Number(r.betweenness) || 0).toFixed(3) + '</td></tr>').join("") +
      '</table></div>';
  }
  function discoverySection() {
    if (!(state.backend && API.auth() && (!collab.active || collab.revealed))) return "";
    let data = state.mapData;
    const rep = state.discoveryReport;
    const attempted = !!(rep && (Number(((rep.metrics || {}).attempts)) || 0) > 0);
    // The map data is a snapshot: if the final included set has changed since it was
    // loaded, it is stale. Never show old "0 included" numbers after labels changed.
    if (data && state.mapDataSig !== mapDataSig(state.project)) {
      state.mapData = null; state.mapDataSig = null; data = null; state.mapDataStale = true;
    }
    const review = reviewHintsSection();
    const clustering = data ? (data.clusters || []).map(c => c.id + "：" + esc((c.keywords || []).join(", "))).join("；") : "";
    return review + '<div class="card"><h2>交互式文献地图 <span class="pill Include">服务器计算</span></h2>' +
      '<p class="muted">基于最终纳入集（由人工筛选与仲裁确定）的作者关键词共现分析：关键词频次、聚类、中心性、年份与期刊分布。全部数值由服务器确定性计算，不经过大模型。</p>' +
      (!data
        ? '<button class="primary" id="btnLoadMap">加载交互式文献地图</button>' +
          (state.mapDataStale ? '<div class="hint">纳入文献有变化 —— 之前加载的地图数据已失效，请重新加载。</div>' : '')
        : '<div class="kv">纳入文献 ' + esc(String(data.included_count)) + ' 条 · 关键词 ' + esc(String((data.keyword_frequency || []).length)) + ' 个 · 聚类 ' + esc(String((data.clusters || []).length)) + ' 个</div>' +
          '<div class="row tight" style="margin-top:6px"><button class="btn-sm" id="btnReloadMap">刷新数据</button>' +
          '<span class="muted">纳入文献变化后请刷新</span></div>' +
          '<h3>关键词共现网络</h3><div id="chartNetwork" style="height:460px;width:100%"></div>' +
          '<div class="grid-2"><div><h3>高频作者关键词</h3><div id="chartKeywords" style="height:320px;width:100%"></div></div>' +
          '<div><h3>年份分布</h3><div id="chartYears" style="height:320px;width:100%"></div></div></div>' +
          '<h3>期刊分布（Top 10）</h3><div id="chartJournals" style="height:320px;width:100%"></div>' +
          centralityHtml(data) +
          '<div class="hint"><b>聚类：</b>' + (clustering || "—") + '</div>') +
      '</div>' +
      '<div class="card"><h2>研究方向报告 <span class="pill ' + (rep && rep.source === "llm" ? "Include" : (rep && attempted ? "Exclude" : "none")) + '">' + (rep && rep.source === "llm" ? "大模型 + DOI 校验" : (rep ? (attempted ? "模型已调用 · 未通过校验" : "离线 / 未调用模型") : "未生成")) + '</span></h2>' +
      '<p class="muted">Discovery Agent 仅用于发现研究模式与缺口，不做任何纳入 / 排除判断；每条方向必须附纳入集内的真实 DOI 与逐字引文回执，未通过校验的方向会被服务器直接剔除。</p>' +
      (!rep ? '<button class="primary" id="btnDiscover">生成研究方向报告（DOI 校验）</button>' : reportHtml(rep)) + '</div>';
  }
  const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  function initChart(el) {
    const chart = window.echarts.init(el), set = chart.setOption.bind(chart);
    chart.setOption = o => {
      const ink = cssVar("--ink"), axis = x => x && Object.assign(x, { axisLabel: Object.assign({ color: ink }, x.axisLabel) });
      axis(o.xAxis); axis(o.yAxis);
      (o.series || []).forEach(s => { if (s.label) s.label.color = ink; });
      (o.legend || []).forEach(l => { l.textStyle = { color: ink }; });
      o.animation = !state.printing;
      set(o);
    };
    mapCharts.push(chart);
    return chart;
  }
  window.addEventListener("resize", () => mapCharts.forEach(c => c.resize()));
  document.addEventListener("litmap-theme", () => { if (state.page === "map") render(); });
  /* Print with the light palette; charts are canvas, so they need a redraw. */
  let screenPalette = "";
  window.addEventListener("beforeprint", () => {
    screenPalette = document.documentElement.dataset.palette;
    document.documentElement.dataset.palette = "light"; state.printing = true;
    if (state.page === "map") render();
  });
  window.addEventListener("afterprint", () => {
    document.documentElement.dataset.palette = screenPalette || "dark"; state.printing = false;
    if (state.page === "map") render();
  });
  function _barOption(labels, values, name) {
    return {
      tooltip: { trigger: "axis" }, grid: { left: 10, right: 24, top: 10, bottom: 10, containLabel: true },
      xAxis: { type: "value", minInterval: 1 }, yAxis: { type: "category", data: labels, axisLabel: { fontSize: 11 } },
      series: [{ type: "bar", data: values, name: name, itemStyle: { color: getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() }, label: { show: true, position: "right" } }]
    };
  }
  function drawMapCharts() {
    const data = state.mapData;
    if (!data || state.page !== "map" || !window.echarts) return;
    const net = $("chartNetwork"), kwEl = $("chartKeywords"), yrEl = $("chartYears"), jrEl = $("chartJournals");
    if (net) {
      const clusters = (data.clusters || []).map(c => c.id);
      const catNames = clusters.concat(["其他"]);
      const nodes = (data.nodes || []).map(n => {
        const cat = (n.cluster && catNames.indexOf(n.cluster) >= 0) ? n.cluster : "其他";
        return { name: n.keyword, value: n.count, degree: n.degree || 0, cluster: n.cluster || "", category: catNames.indexOf(cat), symbolSize: 8 + Math.sqrt(n.count || 1) * 7 };
      });
      const links = [];
      const kws = (data.cooccurrence && data.cooccurrence.keywords) || [];
      const m = (data.cooccurrence && data.cooccurrence.matrix) || [];
      for (let i = 0; i < kws.length; i++) {
        for (let j = i + 1; j < kws.length; j++) {
          const v = (m[i] && m[i][j]) || 0;
          if (v > 0) links.push({ source: kws[i], target: kws[j], value: v, lineStyle: { width: Math.min(6, 0.8 + v) } });
        }
      }
      const chart = initChart(net);
      chart.setOption({
        tooltip: { formatter: p => p.dataType === "edge"
          ? (p.data.source + " ↔ " + p.data.target + " · 共现 " + p.data.value + " 篇")
          : (p.name + "<br>出现 " + p.value + " 次 · degree " + ((p.data && p.data.degree) || 0) + ((p.data && p.data.cluster) ? " · " + p.data.cluster : "")) },
        legend: [{ type: "scroll", bottom: 0, data: catNames }],
        series: [{
          type: "graph", layout: "force", roam: true, draggable: true,
          force: { repulsion: 240, edgeLength: [50, 160], gravity: 0.08 },
          categories: catNames.map(n => ({ name: n })),
          data: nodes, links: links,
          label: { show: true, fontSize: 12, color: cssVar("--ink"), formatter: p => p.name },
          emphasis: { focus: "adjacency" },
          lineStyle: { opacity: 0.45, color: "source" }
        }]
      });
    }
    if (kwEl) {
      const top = (data.keyword_frequency || []).slice(0, 15).reverse();
      const chart = initChart(kwEl);
      chart.setOption(_barOption(top.map(x => x.keyword), top.map(x => x.count), "文献数"));
    }
    if (yrEl) {
      const ys = data.years || [];
      const chart = initChart(yrEl);
      chart.setOption({
        tooltip: { trigger: "axis" }, grid: { left: 10, right: 24, top: 10, bottom: 10, containLabel: true },
        xAxis: { type: "category", data: ys.map(x => String(x.year)), axisLabel: { fontSize: 11 } },
        yAxis: { type: "value", minInterval: 1 },
        series: [{ type: "bar", data: ys.map(x => x.count), name: "文献数", itemStyle: { color: getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() }, barMaxWidth: 36 }]
      });
    }
    if (jrEl) {
      const js = (data.journals || []).slice().reverse();
      const chart = initChart(jrEl);
      chart.setOption(_barOption(js.map(x => x.journal), js.map(x => x.count), "文献数"));
    }
  }
  const fmt = v => (v === undefined || Number.isNaN(v)) ? "—" : (v * 100).toFixed(1) + "%";
  const kf = v => Number.isNaN(v) ? "—" : v.toFixed(3);

  /* ---------- download helper ---------- */
  function download(name, text, mime) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["\uFEFF" + text], { type: mime || "text/plain;charset=utf-8" }));
    a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  /* ---------- collaborative backend mode (Phase 2A) ---------- */
  function copyText(text, done) {
    const fail = () => banner("复制失败：请在上方检索式框里手动选中文字，再按 Ctrl/⌘ + C。", "error");
    if (!navigator.clipboard) return fail();
    navigator.clipboard.writeText(text).then(() => { banner(done, "ok"); toast("已复制"); }, fail);
  }
  function collabErr(prefix, err) {
    const s = err && err.status, msg = err && err.message ? err.message : "未知错误";
    const next = !s && /fetch|network|load failed/i.test(msg) ? "请确认后端服务已启动、网络正常，然后重试。"
      : s === 401 ? "请重新创建或用邀请码加入项目。"
      : s === 403 ? "当前身份没有这个权限，请让负责人（筛选者 A）操作。"
      : s === 409 || s === 423 ? "项目状态可能已变化（已锁定或已揭盲），请刷新页面查看。"
      : s === 429 ? "请求过于频繁或额度已用完，请稍后再试。"
      : s >= 500 ? "请查看后端终端里的日志，再重试。"
      : "请检查填写内容后重试；仍失败可刷新页面。";
    banner(prefix + "：" + msg.replace(/[。.]$/, "") + "。" + next, "error");
  }
  function setProjectFromServer(proj, records, poolInfo, labels, arbitration, prog, prev) {
    const pr = proj.project;
    const a = API.auth();
    const prevFp = prev && prev.importInfo ? prev.importInfo.fingerprint : (prev ? C.poolFingerprint(prev.records) : null);
    const newFp = poolInfo ? poolInfo.fingerprint : null;
    if (!prev || prev.id !== pr.id || (prevFp && newFp && prevFp !== newFp)) resetDiscoveryState();
    state.project = {
      id: pr.id, name: pr.name, description: pr.description || "",
      createdAt: pr.created_at, updatedAt: pr.updated_at,
      query: prev && prev.id === pr.id ? prev.query : null,
      records: records,
      importInfo: poolInfo,
      criteria: {
        inclusion: proj.criteria.inclusion || "", exclusion: proj.criteria.exclusion || "",
        keywords: proj.criteria.keywords || [], exclusionReasons: proj.criteria.exclusionReasons || []
      },
      labels: labels,
      arbitration: arbitration,
      locked: { A: !!prog.locked.A, B: !!prog.locked.B },
      coderName: {
        A: (prev && prev.id === pr.id && prev.coderName.A) || (a.role === "A" ? a.nickname || "Screener A" : "Screener A"),
        B: (prev && prev.id === pr.id && prev.coderName.B) || (a.role === "B" ? a.nickname || "Screener B" : "Screener B")
      }
    };
    if (prog && prog.member_names) {
      if (prog.member_names.A) state.project.coderName.A = prog.member_names.A;
      if (prog.member_names.B) state.project.coderName.B = prog.member_names.B;
    }
    collab.active = true;
    collab.solo = false;
    collab.role = a.role;
    collab.revealed = !!prog.revealed;
    collab.revealedAt = prog.revealed_at;
    collab.progress = prog;
    state.coder = a.role;
    state.undo = [];
  }
  async function loadCollabProject() {
    const a = API.auth();
    if (!a) return false;
    try {
      const [proj, mine, prog] = await Promise.all([API.getProject(), API.getMine(), API.progress()]);
      const poolData = prog.pool_count > 0 ? await API.getPool() : { records: [], pool: proj.pool };
      const prev = state.project && state.project.id === proj.project.id ? state.project : null;
      const labels = { A: {}, B: {} };
      labels[a.role] = mine.labels || {};
      let arbitration = {};
      if (prog.revealed) {
        const all = await API.getAllLabels();
        labels.A = (all.labels && all.labels.A) || {};
        labels.B = (all.labels && all.labels.B) || {};
        try { arbitration = (await API.getArbitration()).arbitration || {}; } catch (e) { arbitration = {}; }
      }
      const p = poolData.pool || proj.pool;
      const hasPool = p && p.validation && (p.validation.rawCount > 0 || p.validation.uniqueCount > 0);
      const importInfo = hasPool ? Object.assign({ format: p.format || "", filename: p.filename || "", imported_at: p.imported_at || "" }, p.validation) : null;
      setProjectFromServer(proj, poolData.records || [], importInfo, labels, arbitration, prog, prev);
      if (a.role === "A") {
        try {
          const room = await API.getRoom();
          collab.room = room.room;
          collab.members = room.members || [];
          API.setRoomCode(room.room.code || "");
          collab.solo = !(room.members || []).some(m => m.role === "B");
          const byRole = {};
          (room.members || []).forEach(m => { byRole[m.role] = m.nickname; });
          if (byRole.A) state.project.coderName.A = byRole.A;
          if (byRole.B) state.project.coderName.B = byRole.B;
        } catch (e) { /* room info is optional */ }
      }
      return true;
    } catch (err) {
      if (err && err.status === 401) {
        API.clearAuth();
        collab.active = false; collab.revealed = false; collab.progress = null; collab.room = null; collab.solo = false;
        state.project = null;
        banner("协作登录已失效，请重新创建或加入项目。", "error");
      } else {
        collabErr("协作项目加载失败", err);
      }
      return false;
    }
  }
  async function pollCollab() {
    if (!collab.active || !state.project || !API.auth()) return;
    let prog;
    try { prog = await API.progress(); } catch (e) { return; }
    const prev = collab.progress || {};
    const changed = JSON.stringify(prog) !== JSON.stringify(prev);
    const poolChanged = prog.pool_count !== prev.pool_count || prog.pool_fingerprint !== prev.pool_fingerprint;
    const justRevealed = prog.revealed && !collab.revealed;
    const justUnrevealed = !prog.revealed && collab.revealed;
    const membersChanged = JSON.stringify(prog.member_names || null) !== JSON.stringify(prev.member_names || null);
    const arbChanged = (prog.arbitration_sig || "") !== (prev.arbitration_sig || "");
    const countsChanged = JSON.stringify(prog.labeled || null) !== JSON.stringify(prev.labeled || null);
    if (!changed && !poolChanged && !justRevealed && !justUnrevealed) return;
    // label counts changed elsewhere (another tab / device): reload the actual labels too,
    // not just the progress numbers — otherwise the maps would show a stale included set.
    if (poolChanged || justRevealed || justUnrevealed || membersChanged || arbChanged || countsChanged) { await loadCollabProject(); }
    else {
      collab.progress = prog;
      state.project.locked = { A: !!prog.locked.A, B: !!prog.locked.B };
    }
    const ae = document.activeElement;
    const typing = ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.tagName === "SELECT");
    if (!typing) render();
  }
  function startCollabPolling() {
    if (collab.timer) return;
    collab.timer = setInterval(pollCollab, 2000);
  }
  function syncLabel(recId, label) {
    if (!collab.active) return;
    const req = label ? API.putLabel(recId, label) : API.deleteLabel(recId);
    req.then(() => API.progress().then(prog => { collab.progress = prog; if (state.page === "screen") render(); }))
      .catch(err => { collabErr("标注同步失败", err); loadCollabProject().then(() => render()); });
  }
  async function afterLock(res) {
    collab.progress = res;
    if (state.project) state.project.locked = { A: !!res.locked.A, B: !!res.locked.B };
    if (res.revealed && !collab.revealed) await loadCollabProject();
    render();
  }
  async function loadStrategyMeta() {
    try { state.strategyStatus = await API.strategyStatus(); } catch (e) { state.strategyStatus = null; }
    try { const r = await API.strategyPresets(); state.ecoPreset = (r && r.presets && r.presets[0]) || null; } catch (e) { state.ecoPreset = null; }
  }
  async function restoreArtifacts() {
    if (!state.project || !API.auth()) return;
    try { const s = await API.getArtifact("strategy"); if (s && s.payload && s.payload.ts) state.project.query = s.payload; } catch (e) { /* optional */ }
    try { const r = await API.getArtifact("report"); if (r && r.payload && r.payload.source) state.discoveryReport = r.payload; } catch (e) { /* optional */ }
    try { const h = await API.getArtifact("hints"); if (h && h.payload && h.payload.source) state.reviewHints = h.payload; } catch (e) { /* optional */ }
  }
  async function initBackend() {
    if (!API) return;
    const ok = await API.available();
    if (!ok) return;
    state.backend = true;
    const a = API.loadAuth();
    if (a) {
      const loaded = await loadCollabProject();
      if (loaded) {
        await loadStrategyMeta();
        await restoreArtifacts();
        if (state._collabPage && PAGES.some(pg => pg.id === state._collabPage)) state.page = state._collabPage;
        else state.page = "home";
        saveSession();
      }
    }
    startCollabPolling();
    render();
  }

  document.addEventListener("click", e => {
    const b = e.target.closest && e.target.closest("[data-figexpand],[data-figback],[data-excreason]");
    if (!b || !state.project) return;
    if (b.dataset.figexpand) { state.figPage = b.dataset.figexpand; state.figPick = null; render(); window.scrollTo(0, 0); return; }
    if (b.dataset.figback) { state.figPage = null; state.figPick = null; render(); return; }
    if (b.dataset.excreason !== undefined) { state.excludeReason = (state.excludeReason || "") === b.dataset.excreason ? "" : b.dataset.excreason; render(); return; }
  });
  document.addEventListener("toggle", e => { if (e.target.id === "xchg") state.xchgOpen = e.target.open; }, true);
  document.addEventListener("toggle", e => {
    const el = e.target;
    if (el && el.dataset && el.dataset.acc) {
      if (state.accOpen) state.accOpen[el.dataset.acc] = el.open;
      if (el.open && state.page === "map") {
        const rs = () => mapCharts.forEach(c => { try { c.resize(); } catch (err) { /* ignore */ } });
        rs(); requestAnimationFrame(rs);
      }
    }
  }, true);
  function okToReplace(p) {
    const n = Object.keys(p.labels.A).length + Object.keys(p.labels.B).length;
    return !n || confirm("导入新文献池会清空已有的 " + n + " 条标注和仲裁结果。建议先导出项目备份。确定继续？");
  }
  async function handleImportFile(f) {
    const p = state.project;
    if (!p || (collab.active && collab.role !== "A")) return banner("只有负责人可导入文献池。", "error");
    if (!/\.(txt|csv|ris)$/i.test(f.name)) {
      state.importError = { filename: f.name, message: "请选择 .txt、.csv 或 .ris 文件。" };
      render(); return banner("请选择 .txt、.csv 或 .ris 文件。", "error");
    }
    if (f.size > MAX_IMPORT_BYTES) {
      const msg = "文件超过 20 MB 上限（当前 " + humanSize(f.size) + "），请精简后再导入。";
      state.importError = { filename: f.name, message: msg };
      render(); return banner(msg, "error");
    }
    state.importError = null;
    let txt;
    try { txt = await f.text(); } catch (e) {
      state.importError = { filename: f.name, message: "读不到这个文件，请确认它没有被移动或占用。" };
      render(); return banner("读不到这个文件，请确认它没有被移动或占用，再重新选择。", "error");
    }
    if (collab.active) {
      if (collab.role !== "A") return banner("只有负责人可导入文献池。", "error");
      try {
        await API.importPool(f.name, txt);
        await loadCollabProject();
        const inf = state.project.importInfo;
        if (inf) inf.size = f.size;
        banner(inf ? "导入成功：" + inf.uniqueCount + " 条（重复 " + inf.duplicates + "，缺摘要 " + inf.missingAbstract + "），已同步给双方。" : "导入成功。", "ok");
        toast("已导入"); render();
      } catch (err) {
        state.importError = { filename: f.name, message: (err && err.message) || "导入失败" };
        render(); collabErr("导入失败", err);
      }
      return;
    }
    const info = C.importFile(f.name, txt);
    if (info.error) {
      state.importError = { filename: f.name, message: info.error };
      render(); return banner("导入失败：" + info.error + "（请用 WoS「纯文本·全记录」或 CSV 重新导出后再试）", "error");
    }
    if (!okToReplace(p)) return;
    p.records = info.records;
    p.importInfo = Object.assign({ format: info.format, filename: f.name, size: f.size }, info.validation);
    p.labels = { A: {}, B: {} }; p.arbitration = {}; state.undo = [];
    persist(); banner("导入成功：" + info.validation.uniqueCount + " 条（重复 " + info.validation.duplicates + "，缺摘要 " + info.validation.missingAbstract + "）。", "ok"); toast("已导入"); render();
  }
  ["dragover", "dragleave", "drop"].forEach(type => document.addEventListener(type, e => {
    if (state.page !== "import") return;
    if (type !== "dragleave") e.preventDefault();
    const zone = $("dropZone"), inside = zone && zone.contains(e.target);
    if (zone) zone.classList.toggle("over", type === "dragover" && inside);
    if (type === "drop" && inside && e.dataTransfer.files[0]) handleImportFile(e.dataTransfer.files[0]);
  }));

  /* ---------- global event delegation ---------- */
  const SLOW = ["btnCollabCreate", "btnCollabJoin", "btnCollabEnterProject", "btnRegenCode", "btnRevokeCode", "btnReveal", "btnUnreveal", "btnInvitePartner", "btnLockMine", "btnExpFinal", "btnExportWord", "btnGen", "btnGenOffline", "btnTestLLM", "btnLoadMap", "btnReloadMap", "btnDiscover", "btnReviewHints", "btnThemeName", "btnDemo", "btnSaveCriteria"];
  document.addEventListener("click", async e => {
    const b = e.target.closest("button"), slow = b && SLOW.includes(b.id);
    if (slow && b.disabled) return;
    const label = slow ? b.textContent : "";
    if (slow) { b.disabled = true; b.textContent = "处理中…"; }
    try { await onClick(e); }
    catch (err) { collabErr("操作没有完成", err); }
    finally { if (slow && b.isConnected) { b.disabled = false; b.textContent = label; } }
  });
  async function onClick(e) {
    const t = e.target.closest("button, [data-page], [data-open], [data-del]");
    if (!t) return;
    const d = t.dataset, p = state.project;
    if (d.rename) { state.renaming = d.rename; render(); $("renameBox").select(); return; }
    if (d.renameSave) return saveRename(d.renameSave);
    if (d.renameCancel) { state.renaming = null; render(); return; }
    if (d.heroExpand) {
      heroTop = (heroTop + 1) % HA_CARDS.length;
      applyHeroSlots();
      return;
    }
    if (d.page) {
      const pgb = t.closest && t.closest(".paper-gallery .pg");
      if (pgb) {
        const artEl = pgb.querySelector(".pg-ph");
        if (artEl) { const r = artEl.getBoundingClientRect(); heroFlip = { kind: "to", page: d.page, rect: { left: r.left, top: r.top, width: r.width, height: r.height } }; }
      } else if (state.page !== "home" && d.page === "home") {
        const ph = document.querySelector(".page-hero-art");
        if (ph) { const r = ph.getBoundingClientRect(); heroFlip = { kind: "back", from: state.page, rect: { left: r.left, top: r.top, width: r.width, height: r.height } }; }
      }
      return switchPage(d.page);
    }
    /* ----- collaborative mode (server) ----- */
    if (t.id === "btnCollabCreate") {
      const name = ($("collabName") && $("collabName").value.trim()) || "";
      if (!name) return banner("请填写项目名称。", "error");
      const nickname = ($("collabNick") && $("collabNick").value.trim()) || "Screener A";
      const description = ($("collabDesc") && $("collabDesc").value.trim()) || "";
      try {
        const res = await API.createProject({ name, description, nickname });
        API.setAuth({ token: res.token, role: res.role, projectId: res.project.id, nickname: res.member.nickname, roomCode: res.room.code });
        state.page = "home"; state.undo = [];
        await loadCollabProject();
        await loadStrategyMeta();
        saveSession();
        banner("已创建协作项目，邀请码：" + res.room.code + "（发给同伴即可加入）。", "ok"); toast("已创建"); render();
      } catch (err) { collabErr("创建失败", err); }
      return;
    }
    if (t.id === "btnCollabJoin") {
      const code = ($("joinCode") && $("joinCode").value.trim()) || "";
      const nickname = ($("joinNick") && $("joinNick").value.trim()) || "";
      if (!code) return banner("请填写邀请码。", "error");
      if (!nickname) return banner("请填写你的昵称。", "error");
      try {
        const res = await API.joinRoom({ code, nickname });
        API.setAuth({ token: res.token, role: res.role, projectId: res.project.id, nickname: res.member.nickname, roomCode: "" });
        state.page = "home"; state.undo = [];
        await loadCollabProject();
        await loadStrategyMeta();
        saveSession();
        banner("已加入协作项目：" + res.project.name, "ok"); toast("已加入"); render();
      } catch (err) { collabErr("加入失败", err); }
      return;
    }
    if (t.id === "btnCollabEnterProject") {
      if (await loadCollabProject()) { toast("已进入协作项目"); switchPage("query"); return; }
      render();
      return;
    }
    if (t.id === "btnCollabLeave") {
      if (!confirm("退出当前协作项目？浏览器会清除你的协作登录（本地单机项目不受影响）；之后可凭邀请码重新加入。")) return;
      API.clearAuth();
      collab.active = false; collab.role = null; collab.revealed = false; collab.progress = null; collab.room = null; collab.solo = false;
      resetDiscoveryState();
      state.project = null; state.undo = []; state.page = "home"; clearSession(); banner(null); render();
      return;
    }
    if (t.id === "btnRegenCode") {
      try {
        const res = await API.regenerateCode();
        collab.room = { code: res.code, active: true };
        API.setRoomCode(res.code);
        banner("已生成新邀请码：" + res.code + "（旧邀请码立即失效）。", "ok"); toast("已更新"); render();
      } catch (err) { collabErr("生成失败", err); }
      return;
    }
    if (t.id === "btnRevokeCode") {
      if (!confirm("撤销当前邀请码？新同伴将无法加入，已加入的同伴不受影响。")) return;
      try {
        await API.revokeCode();
        collab.room = { code: null, active: false };
        API.setRoomCode("");
        banner("邀请码已撤销。", "ok"); toast("已撤销"); render();
      } catch (err) { collabErr("撤销失败", err); }
      return;
    }
    if (t.id === "btnInvitePartner") {
      try {
        const res = await API.regenerateCode();
        collab.room = { code: res.code, active: true };
        API.setRoomCode(res.code);
        banner("已生成邀请码：" + res.code + "。同伴加入后项目将重新进入盲态。", "ok"); toast("已生成邀请码"); render();
      } catch (err) { collabErr("生成邀请码失败", err); }
      return;
    }
    if (t.id === "btnReveal") {
      try {
        const res = await API.reveal();
        collab.revealed = true; collab.revealedAt = res.revealed_at; collab.progress = res.progress;
        await loadCollabProject();
        banner("已揭盲，双方标注均已同步。", "ok"); toast("已揭盲"); render();
      } catch (err) { collabErr("揭盲失败", err); }
      return;
    }
    if (t.id === "btnUnreveal") {
      try {
        await API.unreveal();
        await loadCollabProject();
        banner("已撤销揭盲，标注已解冻，双方回到盲态。", "ok"); toast("已解冻"); render();
      } catch (err) { collabErr("撤销揭盲失败", err); }
      return;
    }
    if (t.id === "btnLockMine") {
      try {
        const res = await API.setLock(true, collab.role);
        await afterLock(res);
        banner("筛选者 " + collab.role + " 已锁定。", "ok"); toast("已锁定");
        if (res.revealed) banner("双方均已锁定，项目已自动揭盲。", "ok");
      } catch (err) { collabErr("锁定失败", err); }
      return;
    }
    if (t.id === "btnExpFinal") {
      try {
        const res = await API.finalExport();
        download(p.name + "_final_included.csv", C.toCSV(res.records || []));
        banner("已导出最终纳入集：" + res.count + " 条。", "ok"); toast("已导出");
      } catch (err) { collabErr("导出失败", err); }
      return;
    }
    if (d.open) return openProject(d.open);
    if (d.del) {
      if (confirm("删除这个项目？此操作不可撤销，建议先导出备份。")) { S.remove(d.del); if (state.project && state.project.id === d.del) { state.project = null; state.undo = []; clearSession(); } render(); }
      return;
    }
    if (d.sample !== undefined) {
      const qEl = $("qQuestion");
      const list = state._sampleList || SAMPLE_TOPICS;
      if (qEl) { qEl.value = list[Number(d.sample)] || ""; qEl.focus(); }
      toast("已填入示例问题");
      return;
    }
    if (t.id === "btnNew") {
      const name = $("newName").value.trim() || "未命名项目";
      // 服务器模式且未登录：创建单人项目（可随时邀请同伴一起盲筛）。
      if (state.backend && !API.auth()) {
        try {
          const res = await API.createProject({ name, solo: true });
          API.setAuth({ token: res.token, role: res.role, projectId: res.project.id, nickname: res.member.nickname, roomCode: "" });
          state.page = "home"; state.undo = [];
          await loadCollabProject();
          await loadStrategyMeta();
          saveSession();
          banner("已创建单人项目：" + name + "（创建后可凭邀请码邀请同伴一起盲筛）。", "ok"); toast("已创建"); render();
        } catch (err) { collabErr("创建失败", err); }
        return;
      }
      // 只新建，不自动进入
      const res = S.save(S.newProject(name));
      if (!res.ok) return banner("新建失败：浏览器存储不可用或已满。", "error");
      banner("已新建项目：" + name + "。点它右侧的「进入」开始第 1 步。", "ok"); toast("已新建"); render(); return;
    }
    if (t.id === "btnGen" || t.id === "btnTestLLM" || t.id === "btnGenOffline") {
      if (state.backend && API.auth() && t.id !== "btnTestLLM") {
        const qText = ($("qQuestion") && $("qQuestion").value.trim()) || "";
        if (!qText) return banner("请先填写研究问题。", "error");
        const ecoNow = !!($("qEco") && $("qEco").checked);
        const wcNow = ecoNow && !!(($("qEcoWC") || {}).checked);
        const oldCjk = ((p.query && p.query.concepts) || []).some(x => /[\u3400-\u9fff]/.test(String(x)));
        // 已有结果且问题、预设开关、WC 开关都没变（且旧结果不是中文概念）：直接查看保存结果，不重新调用模型
        if (t.id === "btnGen" && p.query && p.query.ts && p.query.question === qText
            && (p.query.preset === "ecology") === ecoNow && !!p.query.wcEnabled === wcNow && !oldCjk) {
          toast("已显示保存的检索式结果，无需重新生成"); return;
        }
        const eco = ecoNow;
        state.ecoOn = eco;
        try {
          const wcOn = wcNow;
          state.ecoWC = wcOn;
          const res = await API.strategyGenerate({ question: qText, preset: eco ? "ecology" : null, offline: t.id === "btnGenOffline", wc_limit: wcOn });
          p.query = res;
          try { state.strategyStatus = await API.strategyStatus(); } catch (e) { /* status refresh is optional */ }
          try { await API.saveArtifact("strategy", res); } catch (e) { /* non-fatal */ }
          render(); toast(res.source === "llm" ? "已生成并通过校验" : "已用离线模板生成");
        } catch (err) {
          p.query = offlineQuery(qText, "服务器生成失败：" + (err && err.message ? err.message : "未知错误"));
          render(); toast("已回退离线模板");
        }
        return;
      }
      L.settings.endpoint = $("qEndpoint").value.trim();
      L.settings.model = $("qModel").value.trim();
      L.settings.apiKey = $("qKey").value.trim();
      if (t.id === "btnTestLLM") {
        const r = await L.testConnection();
        return banner(r.message, r.ok ? "ok" : "error");
      }
      const res = await L.generate($("qQuestion").value, true);
      if (res.error) return banner(res.error, "error");
      p.query = res; persist(); render(); toast("已保存"); return;
    }
    if (t.id === "btnCopyTs") {
      const txt = (state.backend && API.auth() && p.query && p.query.combinedQuery) ? p.query.combinedQuery : p.query.ts;
      copyText(txt, "检索式已复制。"); return;
    }
    if (t.id === "btnCopyCombined") {
      copyText((p.query && (p.query.combinedQuery || p.query.ts)) || "", "合并检索式已复制。"); return;
    }
    if (t.id === "btnLoadMap" || t.id === "btnReloadMap") {
      t.disabled = true; t.textContent = "加载中…";
      try {
        const res = await API.mapData();
        state.mapData = res.map;
        state.mapDataSig = mapDataSig(p);
        state.mapDataStale = false;
        render(); toast("已加载文献地图");
      } catch (err) { collabErr("文献地图加载失败", err); }
      return;
    }
    if (t.id === "btnDiscover") {
      t.disabled = true; t.textContent = "生成中…";
      try {
        const res = await API.mapDiscover({});
        state.discoveryReport = res;
        if (res.map) { state.mapData = res.map; state.mapDataSig = mapDataSig(p); state.mapDataStale = false; }
        try { await API.saveArtifact("report", res); } catch (e) { /* non-fatal */ }
        render(); toast(res.source === "llm" ? "已生成方向报告" : "已生成离线结果");
      } catch (err) { collabErr("方向报告生成失败", err); }
      return;
    }
    if (t.id === "btnDownloadReport") {
      if (!state.discoveryReport) return;
      download(p.name + "_research_directions.json", JSON.stringify(state.discoveryReport, null, 2), "application/json");
      toast("已导出"); return;
    }
    if (t.id === "btnExportWord") {
      if (state.backend && API.auth()) {
        try { await API.reportDocx(p.name); toast("已导出 Word 报告 (.docx)"); }
        catch (err) { collabErr("导出 Word 失败", err); }
        return;
      }
      downloadWordReport(p); return;
    }
    if (t.id === "btnExportPy") { download("litmap_figures.py", pythonFigureCode(), "text/x-python"); toast("已导出 Python 代码"); return; }
    if (t.id === "btnExportR") { download("litmap_figures.R", rFigureCode(), "text/plain"); toast("已导出 R 代码"); return; }
    if (t.id === "btnExportCsv") { download("litmap_pool.csv", reportCsv(p), "text/csv"); toast("已导出数据 CSV"); return; }
    if (d.figpng) { exportFigPng(d.figpng); return; }
    if (t.id === "btnThemeCluster") {
      const k = parseInt(($("themeK") && $("themeK").value) || "4", 10);
      if (p) { themeState = computeTheme(p, Math.max(2, Math.min(8, k || 4))); themeState.projectId = p.id; saveTheme(); render(); }
      return;
    }
    if (t.id === "btnThemeView") { if (themeState) { themeState.view = themeState.view === "map" ? "list" : "map"; render(); } return; }
    if (t.id === "btnThemeName") {
      if (!(state.backend && API.auth())) return;
      const ts = ensureTheme(p);
      try {
        const res = await API.mapThemes({ clusters: ts.groups.map(g => ({ id: g.id, record_ids: g.recordIds })) });
        if (res && res.source === "llm" && res.themes && res.themes.length) {
          const byId = {};
          res.themes.forEach(th => { byId[th.id] = th; });
          ts.groups.forEach(g => {
            const th = byId[g.id];
            if (th && th.name) { g.name = th.name; g.modelNamed = true; }
            if (th && th.summary) g.summary = th.summary;
            if (th && th.evidence && th.evidence.length) { ts.reps[g.id] = th.evidence.map(e => e.rec_id); g.evidence = th.evidence; }
          });
          saveTheme(); render(); toast("已用模型命名分组");
        } else {
          const why = (res && (res.fallbackReason || res.message)) || "未生成分组命名（离线）";
          banner("未用模型命名分组：" + why + (res && res.limited ? "（" + res.limited + "）" : ""), "error"); render();
        }
      } catch (err) { collabErr("分组命名失败", err); }
      return;
    }
    if (d.themeDot) {
      if (themeState) { themeState.selectedStudy = d.themeDot; const g = themeState.groups.find(x => x.recordIds.includes(d.themeDot)); themeState.selectedGroup = g ? g.id : null; render(); }
      return;
    }
    if (d.renameGroup) {
      if (themeState) { themeState.renaming = d.renameGroup; render(); const el = $("themeRename"); if (el) { el.focus(); el.select(); } }
      return;
    }
    if (d.pickMerge) {
      if (!themeState) return;
      if (!themeState.mergePick) { themeState.mergePick = d.pickMerge; render(); toast("已选中该组，再点另一组的「合并」完成合并"); }
      else if (themeState.mergePick === d.pickMerge) { themeState.mergePick = null; render(); }
      else {
        const a = themeState.groups.find(g => g.id === themeState.mergePick);
        const b = themeState.groups.find(g => g.id === d.pickMerge);
        if (a && b) { a.recordIds = a.recordIds.concat(b.recordIds); a.name = a.name + " + " + b.name; themeState.groups = themeState.groups.filter(g => g.id !== b.id); themeState.mergePick = null; saveTheme(); render(); toast("已合并分组"); }
      }
      return;
    }
    if (d.doMove) {
      if (!themeState) return;
      const srcSel = document.querySelector('[data-move-study]');
      const srcId = srcSel ? srcSel.value : "";
      const targetGid = $("themeMoveTarget") ? $("themeMoveTarget").value : "";
      if (!srcId || !targetGid) return banner("请选择要移动的文献和目标分组。", "error");
      const srcGroup = themeState.groups.find(g => g.recordIds.includes(srcId));
      const tgtGroup = themeState.groups.find(g => g.id === targetGid);
      if (!srcGroup || !tgtGroup || srcGroup.id === tgtGroup.id) return;
      srcGroup.recordIds = srcGroup.recordIds.filter(id => id !== srcId);
      tgtGroup.recordIds.push(srcId);
      saveTheme(); render(); toast("已移动文献到「" + tgtGroup.name + "」");
      return;
    }
    if (t.id === "btnReviewHints") {
      try {
        const res = await API.reviewHints({});
        state.reviewHints = res;
        try { await API.saveArtifact("hints", res); } catch (e) { /* non-fatal */ }
        render(); toast(res.source === "llm" ? "已生成复核提醒" : "未生成（离线）");
      } catch (err) { collabErr("复核提醒生成失败", err); }
      return;
    }
    if (t.id === "btnDemo") {
      if (collab.active) {
        if (collab.role !== "A") return banner("只有负责人可导入文献池。", "error");
        try {
          await API.importPool("demo_wos.txt", D.wosText());
          await loadCollabProject();
          state.importError = null;
          banner("已加载 12 条虚构演示记录（已同步给双方）。", "ok"); toast("已导入"); render();
        } catch (err) { collabErr("导入失败", err); }
        return;
      }
      if (!okToReplace(p)) return;
      const txt = D.wosText(), info = C.importFile("demo_wos.txt", txt);
      p.records = info.records;
      p.importInfo = Object.assign({ format: info.format, filename: "demo_wos.txt", size: txt.length }, info.validation);
      p.labels = { A: {}, B: {} }; p.arbitration = {}; state.undo = [];
      state.importError = null;
      persist();
      banner("已载入 12 条演示记录（虚构数据）。", "ok"); toast("已保存"); render(); return;
    }
    if (t.id === "btnSuggestKw") {
      const q = (p.query && p.query.question) || "";
      const rawSug = cleanKwList((p.query && p.query.concepts) || C.generateTsOffline(q).concepts);
      // 高亮词要匹配英文文献：过滤掉中文候选词
      let sug = rawSug.filter(x => !/[\u3400-\u9fff]/.test(x));
      // 旧的检索结果 concepts 可能还是中文 → 退回从 TS= 检索式里抽英文词（不调用模型、不翻译）
      if (!sug.length) sug = cleanKwList(tsTermsForHighlight(p.query && p.query.ts));
      const cur = cleanKwList($("cKw").value.split(/[,，]/));
      $("cKw").value = Array.from(new Set(cur.concat(sug))).join(", ");
      banner(sug.length
        ? "已从检索结果补充候选高亮词（英文），请人工核对。"
        : "这条检索结果里没有英文候选词 —— 请点「生成 TS 检索式」重新生成，或手动填写英文高亮词。", sug.length ? "ok" : "error");
      return;
    }
    if (t.id === "btnDraftRules") {
      const q = (p.query && p.query.question) || "";
      const concepts = (((p.query && p.query.concepts) || C.generateTsOffline(q).concepts) || [])
        .map(c => String(c).trim()).filter(Boolean);
      const cs = concepts.join(" / ") || "核心概念";
      const inclDraft = "纳入：研究对象或核心议题涉及 " + cs + "；\n纳入：属于实证研究，有数据、样本或案例分析；\n纳入：与「" + (q || "研究问题") + "」直接相关。";
      const exclDraft = "排除：不涉及核心概念（" + cs + "）；\n排除：综述、评论、社论等非实证研究；\n排除：无摘要且无法获取全文。";
      const inclEl = $("cIncl"), exclEl = $("cExcl"), reasonEl = $("cReasons");
      let filled = 0, kept = 0;
      if (inclEl) { if (!inclEl.value.trim()) { inclEl.value = inclDraft; filled++; } else kept++; }
      if (exclEl) { if (!exclEl.value.trim()) { exclEl.value = exclDraft; filled++; } else kept++; }
      if (reasonEl) {
        const curReasons = reasonEl.value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
        const merged = Array.from(new Set(curReasons.concat(["不涉及核心概念", "非实证研究", "无全文"])));
        if (merged.length !== curReasons.length) { reasonEl.value = merged.join(", "); filled++; } else kept++;
      }
      banner(kept
        ? "已生成候选规则草案并填入空白栏位；已有内容未被覆盖，请结合研究问题核对后再保存。"
        : "已生成候选规则草案（可自由编辑），请按研究问题核对后再保存。", "ok");
      toast("已生成草案");
      return;
    }
    if (t.id === "btnSaveCriteria") {
      const crit = {
        inclusion: $("cIncl").value, exclusion: $("cExcl").value,
        keywords: cleanKwList($("cKw").value.split(/[,，]/)),
        exclusionReasons: cleanKwList($("cReasons").value.split(/[,，]/))
      };
      if (collab.active) {
        if (collab.role !== "A") return banner("只有负责人可修改筛选规则。", "error");
        try {
          const res = await API.saveCriteria(crit);
          p.criteria = { inclusion: res.criteria.inclusion, exclusion: res.criteria.exclusion,
            keywords: res.criteria.keywords || [], exclusionReasons: res.criteria.exclusionReasons || [] };
          banner("筛选规则已保存并同步给双方。", "ok"); toast("已保存"); switchPage("screen");
        } catch (err) { collabErr("保存失败", err); }
        return;
      }
      p.criteria = crit;
      persist(); banner("筛选规则已保存。", "ok"); toast("已保存"); switchPage("screen"); return;
    }
    if (d.coder) { state.coder = d.coder; state.screenIdx = 0; render(); return; }
    if (d.sfilter) { state.screenFilter = d.sfilter; state.screenIdx = 0; render(); return; }
    if (d.reviewRec) {
      const idx = (state.project.records || []).findIndex(r => r.rec_id === d.reviewRec);
      if (idx < 0) return;
      state.coder = "A";
      state.screenFilter = "all";
      window.LitFX.go(() => { state.page = "screen"; state.screenIdx = idx; saveSession(); render(); });
      return;
    }
    if (t.id === "btnPinToggle") { state.screenPin = !state.screenPin; try { localStorage.setItem("litmap_screen_pin", state.screenPin ? "1" : "0"); } catch (e) { /* ignore */ } render(); return; }
    if (t.id === "btnPrint") { window.print(); return; }
    if (t.id === "btnPrev") { state.screenIdx = Math.max(0, state.screenIdx - 1); render(); return; }
    if (t.id === "btnNext") { state.screenIdx = Math.min(visibleRecords().length - 1, state.screenIdx + 1); render(); return; }
    if (t.id === "btnSaveLabel") {
      const r = visibleRecords()[state.screenIdx], coder = state.coder;
      if (!r || p.locked[coder] || (collab.active && collab.revealed && !collab.solo)) return;
      const old = p.labels[coder][r.rec_id];
      if (!old || !old.decision) {
        banner("请先点击「纳入 / 排除 / 存疑」之一，再保存标注。", "error"); return;
      }
      state.undo.push({ coder, recId: r.rec_id, prev: JSON.parse(JSON.stringify(old)) });
      if (state.undo.length > 50) state.undo.shift();
      const reasonEl = $("sReason");
      p.labels[coder][r.rec_id] = {
        decision: old.decision,
        reason: reasonEl ? reasonEl.value : old.reason || "",
        note: $("sNote") ? $("sNote").value : "", at: new Date().toISOString()
      };
      persist(); syncLabel(r.rec_id, p.labels[coder][r.rec_id]);
      banner("已保存 " + r.rec_id + " 的标注。", "ok"); toast("已保存");
      render(); return;
    }
    if (t.id === "btnUndo") {
      const u = state.undo.pop();
      if (!u) return;
      if (u.prev) p.labels[u.coder][u.recId] = u.prev; else delete p.labels[u.coder][u.recId];
      if (collab.active) {
        if (u.coder === collab.role) syncLabel(u.recId, p.labels[u.coder][u.recId] || null);
        state.screenFilter = "all";
        const list = visibleRecords();
        const j = list.findIndex(r => r.rec_id === u.recId);
        state.screenIdx = j >= 0 ? j : 0;
        toast("已撤销上一步"); render(); return;
      }
      state.coder = u.coder;
      state.screenFilter = "all";
      const list = visibleRecords();
      const j = list.findIndex(r => r.rec_id === u.recId);
      state.screenIdx = j >= 0 ? j : 0;
      persist(); toast("已撤销上一步"); render(); return;
    }
    if (d.unlock) {
      if (collab.active) {
        try {
          const res = await API.setLock(false, d.unlock);
          await afterLock(res);
          toast("已解锁");
        } catch (err) { collabErr("解锁失败", err); }
        return;
      }
      if (confirm("确认交接完成、解锁筛选者 " + d.unlock + "？")) { p.locked[d.unlock] = false; persist(); toast("已解锁"); render(); }
      return;
    }
    if (t.id === "btnLockA" || t.id === "btnLockB") {
      const c = t.id === "btnLockA" ? "A" : "B";
      if (collab.active) {
        try {
          const res = await API.setLock(!state.project.locked[c], c);
          await afterLock(res);
          toast(state.project.locked[c] ? "已锁定" : "已解锁");
        } catch (err) { collabErr("操作失败", err); }
        return;
      }
      p.locked[c] = !p.locked[c]; persist(); banner("筛选者 " + c + (p.locked[c] ? " 已锁定。" : " 已解锁。"), "ok"); toast(p.locked[c] ? "已锁定" : "已解锁"); render(); return;
    }
    if (d.arbsave) {
      const id = d.arbsave, sel = document.querySelector('[data-arb="' + id + '"]');
      const note = document.querySelector('[data-arbnote="' + id + '"]');
      if (!sel || !sel.value) return banner("请先选择仲裁结果。", "error");
      if (collab.active) {
        if (collab.role !== "A") return banner("只有负责人可仲裁。", "error");
        try {
          const res = await API.putArbitration(id, { decision: sel.value, reason: note ? note.value : "" });
          p.arbitration[id] = res.arbitration;
          banner("已记录仲裁：" + id + " → " + sel.value, "ok"); toast("已保存"); render();
        } catch (err) { collabErr("仲裁保存失败", err); }
        return;
      }
      p.arbitration[id] = { decision: sel.value, by: p.coderName.A || "Arbitrator", at: new Date().toISOString(), reason: note ? note.value : "" };
      persist(); banner("已记录仲裁：" + id + " → " + sel.value, "ok"); toast("已保存"); render(); return;
    }
    if (d.expcoder) { download(p.name + "_coder" + d.expcoder + ".csv", S.exportCoderLabels(p, d.expcoder)); toast("已导出"); return; }
    if (d.impcoder) {
      state._impCoder = d.impcoder; $("coderFile").click(); return;
    }
    if (t.id === "btnExpCsv") {
      const rows = p.records.map(r => {
        const a = p.labels.A[r.rec_id] || {}, b = p.labels.B[r.rec_id] || {}, arb = p.arbitration[r.rec_id] || {};
        return { rec_id: r.rec_id, title: r.title, year: r.year || "", journal: r.journal || "", doi: r.doi || "",
          author_keywords: r.author_keywords || "", decision_A: a.decision || "", reason_A: a.reason || "", note_A: a.note || "",
          decision_B: b.decision || "", reason_B: b.reason || "", note_B: b.note || "",
          arbitration: arb.decision || "", arbitrator: arb.by || "", arbitration_at: arb.at || "", arbitration_reason: arb.reason || "" };
      });
      download(p.name + "_screening.csv", C.toCSV(rows)); toast("已导出"); return;
    }
    if (t.id === "btnExpJson") { download(p.name + "_backup.json", S.exportJSON(p), "application/json"); toast("已导出"); return; }
    if (t.id === "btnBackup") { if (p) { download(p.name + "_backup.json", S.exportJSON(p), "application/json"); toast("已导出"); } else banner("请先打开项目。", "error"); return; }
    if (t.id === "btnImportBackup") { $("backupFile").click(); return; }
  }

  document.addEventListener("change", async e => {
    const t = e.target, p = state.project;
    if (t.id === "qEco") {
      state.ecoOn = !!t.checked;
      return;
    }
    if (t.id === "qEcoWC") {
      state.ecoWC = !!t.checked;
      return;
    }
    if ((t.id === "sReason" || t.id === "sNote") && state.page === "screen") { saveLabelMeta(); return; }
    if (t.id === "qPreset") {
      const preset = L.PRESETS[Number(t.value)];
      if (preset && preset.endpoint) {
        $("qEndpoint").value = preset.endpoint;
        $("qModel").value = preset.model;
      }
      return;
    }
    if (t.id === "impFile" && t.files[0]) { const f = t.files[0]; t.value = ""; await handleImportFile(f); return; }
    if (t.id === "coderFile" && t.files[0] && state._impCoder) {
      const txt = await t.files[0].text();
      const res = S.importCoderLabels(p, state._impCoder, txt);
      persist();
      const msg = "导入 " + res.added + " 条标签，冲突 " + res.conflict + " 条；池指纹 " + res.fingerprint +
        " 与当前" + (res.fingerprint === (p.importInfo ? p.importInfo.fingerprint : C.poolFingerprint(p.records)) ? "一致" : "不一致（请核对文献池！）");
      render();
      const cm = $("coderMsg"); if (cm) cm.textContent = msg;
      banner(msg, res.conflict ? "error" : "ok");
    }
    if (t.id === "backupFile" && t.files[0]) {
      const txt = await t.files[0].text(), proj = S.importJSON(txt);
      if (proj.error) return banner("导入备份失败：" + proj.error, "error");
      state.project = proj; state.undo = []; persist(); saveSession(); banner("已恢复项目：" + proj.name, "ok"); toast("已导入"); render();
    }
  });

  window.LitFX.rerender = render;
  if (!restoreSession()) state.page = "home";
  render();
  initBackend();
  (function hideBootLoader() {
    const el = document.getElementById("bootLoader");
    if (!el) return;
    // let the A, berry sprig and sparks play (min ~2.15s from navigation start), then fade out
    const waited = (window.performance && performance.now) ? performance.now() : 0;
    const delay = Math.max(0, 2150 - waited);
    setTimeout(() => {
      el.classList.add("out");
      setTimeout(() => { if (el.parentNode) el.parentNode.removeChild(el); }, 480);
    }, delay);
  })();
})();

/* Presentation only: theme toggle, page transition and a small decision stamp. */
(function () {
  const box = document.getElementById("content"), btn = document.getElementById("btnTheme");
  if (!box || !btn) return;
  const THEMES = [["olive", "橄榄"]];
  let start = 0;
  try { start = Math.max(0, THEMES.findIndex(t => t[0] === localStorage.getItem("litmap_theme"))); } catch (e) { /* storage unavailable */ }
  window.LitFX.themeSwitch(btn, THEMES, start, i => {
    const id = THEMES[i][0], root = document.documentElement;
    root.dataset.palette = (id === "light" || id === "paper") ? "light" : "dark";
    root.dataset.skin = id;
    try { localStorage.setItem("litmap_theme", id); } catch (e) { /* ignore */ }
    document.dispatchEvent(new CustomEvent("litmap-theme"));
  });
  const STAMP = {
    Include: ["--green", '<path d="M50 88C10 62 2 40 8 25 17 5 41 7 50 24 59 7 83 5 92 25c6 15-2 37-42 63z"/>'],
    Exclude: ["--red", '<path fill-rule="evenodd" d="M18 92V44a32 32 0 0 1 64 0v48L70 82 60 92 50 82 40 92 30 82zM34 42a5 6 0 1 0 10 0 5 6 0 1 0-10 0zM56 42a5 6 0 1 0 10 0 5 6 0 1 0-10 0z"/>'],
    Unclear: ["--amber", '<ellipse cx="50" cy="66" rx="29" ry="24"/><circle cx="17" cy="42" r="12"/><circle cx="37" cy="21" r="12"/><circle cx="63" cy="21" r="12"/><circle cx="83" cy="42" r="12"/>']
  };
  function stamp(d) {
    const card = box.querySelector(".record"), b = box.querySelector('[data-decide="' + d + '"]');
    if (!card || !b || b.disabled) return;
    const r = card.getBoundingClientRect(), el = document.createElement("div");
    el.className = "stamp"; el.setAttribute("aria-hidden", "true");
    el.style.left = (r.right - 120) + "px"; el.style.top = Math.max(80, r.top + 20) + "px";
    el.innerHTML = '<svg viewBox="0 0 100 100" style="fill:var(' + STAMP[d][0] + ')">' + STAMP[d][1] + "</svg>";
    document.body.appendChild(el);
    el.animate([{ transform: "scale(1.6)", opacity: 0 }, { transform: "rotate(-8deg)", opacity: 1, offset: .3 }, { transform: "rotate(-8deg)", opacity: 1, offset: .75 }, { opacity: 0 }], { duration: 600, fill: "both" }).onfinish = () => el.remove();
  }
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-decide]");
    if (b) stamp(b.dataset.decide);
  }, true);
  document.addEventListener("keydown", e => {
    if (e.repeat || e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    const d = { i: "Include", e: "Exclude", u: "Unclear" }[e.key.toLowerCase()];
    if (d) stamp(d);
  }, true);
  document.addEventListener("click", e => {
    if (!e.target.closest("#nav [data-page]")) return;
    box.classList.remove("enter"); void box.offsetWidth; box.classList.add("enter");
    setTimeout(() => box.classList.remove("enter"), 400);
  });
})();
