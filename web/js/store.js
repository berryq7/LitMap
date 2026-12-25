/* LitMap store: localStorage persistence, project CRUD, quota guard, JSON backup. */
(function (root) {
  "use strict";
  const KEY = "litmap_projects_v1";
  const CORE = root.LitCore;

  function readAll() {
    try {
      const raw = localStorage.getItem(KEY);
      return raw ? JSON.parse(raw) : {};
    } catch (e) {
      return {};
    }
  }
  function writeAll(projects) {
    try {
      localStorage.setItem(KEY, JSON.stringify(projects));
      return { ok: true };
    } catch (e) {
      const quota = e && (e.name === "QuotaExceededError" || e.code === 22);
      return { ok: false, quota, error: String(e) };
    }
  }
  function newProject(name) {
    const id = "P" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    return {
      id, name: name || "Untitled project", createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(),
      query: null,                // { question, concepts, ts, tsChecked, source }
      records: [],                // imported pool
      importInfo: null,           // validation report from core.importFile
      criteria: { inclusion: "", exclusion: "", keywords: [], exclusionReasons: [] },
      labels: { A: {}, B: {} },   // rec_id -> { decision, reason, note, at }
      arbitration: {},            // rec_id -> { decision, by, at, reason }
      locked: { A: false, B: false },
      coderName: { A: "Coder A", B: "Coder B" }
    };
  }
  function save(project) {
    const all = readAll();
    project.updatedAt = new Date().toISOString();
    all[project.id] = project;
    const res = writeAll(all);
    return { ...res, bytes: (localStorage.getItem(KEY) || "").length };
  }
  function get(id) { return readAll()[id] || null; }
  function list() {
    return Object.values(readAll()).sort((a, b) => (b.updatedAt || "").localeCompare(a.updatedAt || ""));
  }
  function remove(id) {
    const all = readAll();
    delete all[id];
    return writeAll(all);
  }
  function exportJSON(project) {
    return JSON.stringify({ app: "LitMap", version: 1, exportedAt: new Date().toISOString(), project }, null, 2);
  }
  function importJSON(text) {
    try {
      const obj = JSON.parse(text);
      const p = obj && obj.project ? obj.project : obj;
      if (!p || !Array.isArray(p.records) || !p.labels) throw new Error("Not a valid LitMap project file");
      p.labels.A = p.labels.A || {};
      p.labels.B = p.labels.B || {};
      p.arbitration = p.arbitration || {};
      p.criteria = p.criteria || { inclusion: "", exclusion: "", keywords: [], exclusionReasons: [] };
      p.locked = p.locked || { A: false, B: false };
      p.coderName = p.coderName || { A: "Coder A", B: "Coder B" };
      return p;
    } catch (e) {
      return { error: String(e) };
    }
  }
  function exportCoderLabels(project, coder) {
    return CORE.toCSV(
      project.records.map(r => {
        const l = (project.labels[coder] || {})[r.rec_id] || {};
        return { rec_id: r.rec_id, fingerprint: CORE.recordFingerprint(r), title: r.title, doi: r.doi,
          decision: l.decision || "", reason: l.reason || "", note: l.note || "", at: l.at || "" };
      }),
      ["rec_id", "fingerprint", "title", "doi", "decision", "reason", "note", "at"]
    );
  }
  function importCoderLabels(project, coder, csvText) {
    const rows = CORE.parseCSV(csvText);
    const byId = {}, byFp = {};
    for (const r of rows) {
      if (r.rec_id) byId[r.rec_id] = r;
      if (r.fingerprint) byFp[r.fingerprint] = r;
    }
    let added = 0, conflict = 0;
    for (const rec of project.records) {
      const row = byId[rec.rec_id] || byFp[CORE.recordFingerprint(rec)];
      if (!row || !CORE.DECISIONS.includes(row.decision)) continue;
      const existing = project.labels[coder][rec.rec_id];
      if (existing && existing.decision && existing.decision !== row.decision) conflict++;
      project.labels[coder][rec.rec_id] = {
        decision: row.decision, reason: row.reason || "", note: row.note || "", at: row.at || new Date().toISOString()
      };
      added++;
    }
    return { added, conflict, fingerprint: project.importInfo ? project.importInfo.fingerprint : CORE.poolFingerprint(project.records) };
  }

  root.LitStore = { KEY, readAll, writeAll, newProject, save, get, list, remove,
    exportJSON, importJSON, exportCoderLabels, importCoderLabels };
})(window);
