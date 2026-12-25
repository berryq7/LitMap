/* LitMap API client for the Phase 2A collaborative backend.
   Additive only: file:// offline mode never calls these functions.
   The role token lives in localStorage under its own key (litmap_collab_v1)
   and is never stored inside project data. */
(function (root) {
  "use strict";
  const COLLAB_KEY = "litmap_collab_v1";
  let authState = null; // { token, role, projectId, nickname, roomCode }

  function saveAuth(a) {
    authState = a;
    try {
      if (a) localStorage.setItem(COLLAB_KEY, JSON.stringify(a));
      else localStorage.removeItem(COLLAB_KEY);
    } catch (e) { /* storage unavailable: keep in memory only */ }
  }
  function loadAuth() {
    try {
      const raw = localStorage.getItem(COLLAB_KEY);
      if (!raw) { authState = null; return null; }
      const a = JSON.parse(raw);
      if (!a || !a.token || !a.projectId || (a.role !== "A" && a.role !== "B")) { authState = null; return null; }
      authState = { token: a.token, role: a.role, projectId: a.projectId, nickname: a.nickname || "", roomCode: a.roomCode || "" };
      return authState;
    } catch (e) { authState = null; return null; }
  }
  function setAuth(a) { saveAuth({ token: a.token, role: a.role, projectId: a.projectId, nickname: a.nickname || "", roomCode: a.roomCode || "" }); }
  function clearAuth() { saveAuth(null); }
  function auth() { return authState; }
  function setRoomCode(code) {
    if (!authState) return;
    authState.roomCode = code || "";
    try { localStorage.setItem(COLLAB_KEY, JSON.stringify(authState)); } catch (e) { /* ignore */ }
  }

  async function request(path, method, body) {
    const opts = { method: method || "GET", headers: {} };
    if (authState && authState.token) opts.headers["Authorization"] = "Bearer " + authState.token;
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(path, opts);
    } catch (e) {
      const err = new Error("无法连接服务器");
      err.status = 0;
      throw err;
    }
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      const err = new Error((data && data.detail) || ("请求失败（" + res.status + "）"));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  async function available() {
    if (!/^https?:$/.test(location.protocol)) return false;
    try {
      const res = await fetch("/api/health", { headers: { Accept: "application/json" } });
      if (!res.ok) return false;
      const data = await res.json();
      return !!(data && data.status === "ok");
    } catch (e) { return false; }
  }

  async function download(path, filename) {
    const opts = { method: "GET", headers: {} };
    if (authState && authState.token) opts.headers["Authorization"] = "Bearer " + authState.token;
    const res = await fetch(path, opts);
    if (!res.ok) {
      let detail = "下载失败（" + res.status + "）";
      try { const d = await res.json(); if (d && d.detail) detail = d.detail; } catch (e) { /* ignore */ }
      const err = new Error(detail); err.status = res.status; throw err;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return true;
  }

  root.LitApi = {
    available,
    loadAuth, setAuth, clearAuth, auth, setRoomCode,
    createProject: (body) => request("/api/projects", "POST", body),
    joinRoom: (body) => request("/api/rooms/join", "POST", body),
    getRoom: () => request("/api/room"),
    regenerateCode: () => request("/api/rooms/regenerate", "POST", {}),
    revokeCode: () => request("/api/rooms/revoke", "POST", {}),
    getProject: () => request("/api/project"),
    updateProject: (body) => request("/api/project", "PATCH", body),
    getPool: () => request("/api/pool"),
    importPool: (filename, text) => request("/api/pool/import", "POST", { filename, text }),
    saveCriteria: (body) => request("/api/criteria", "PUT", body),
    getMine: () => request("/api/labels/mine"),
    putLabel: (recId, label) => request("/api/labels/" + encodeURIComponent(recId), "PUT", label),
    deleteLabel: (recId) => request("/api/labels/" + encodeURIComponent(recId), "DELETE"),
    getAllLabels: () => request("/api/labels/all"),
    getRoleLabels: (role) => request("/api/labels/" + encodeURIComponent(role)),
    progress: () => request("/api/progress"),
    setLock: (locked, role) => request("/api/lock", "POST", role ? { locked, role } : { locked }),
    reveal: () => request("/api/reveal", "POST", {}),
    unreveal: () => request("/api/unreveal", "POST", {}),
    getArbitration: () => request("/api/arbitration"),
    putArbitration: (recId, body) => request("/api/arbitration/" + encodeURIComponent(recId), "PUT", body),
    finalExport: () => request("/api/export/final"),
    /* Phase 2B: backend-hosted strategy agent + map discovery (key stays on the server) */
    strategyStatus: () => request("/api/strategy/status"),
    strategyPresets: () => request("/api/strategy/presets"),
    strategyGenerate: (body) => request("/api/strategy/generate", "POST", body),
    mapData: () => request("/api/map/data"),
    mapDiscover: (body) => request("/api/map/discover", "POST", body || {}),
    mapThemes: (body) => request("/api/map/themes", "POST", body || {}),
    reviewHints: (body) => request("/api/review/hints", "POST", body || {}),
    /* Layer C: persist generated agent results so refresh never re-burns credits */
    getArtifact: (kind) => request("/api/artifacts/" + encodeURIComponent(kind)),
    saveArtifact: (kind, payload) => request("/api/artifacts/" + encodeURIComponent(kind), "PUT", { payload }),
    reportDocx: (name) => download("/api/export/report.docx", (name || "litmap") + "_report.docx")
  };
})(window);
