/* LitMap core: pure functions, no DOM, no storage. Shared reference for the browser app
   and the golden test page. Keep numbers aligned with litmap/core/ (Python reference). */
(function (root) {
  "use strict";

  const COLUMNS = ["rec_id", "title", "year", "journal", "doi", "abstract",
    "author_keywords", "authors", "doc_type"];
  const DECISIONS = ["Include", "Exclude", "Unclear"];

  /* ---------- normalization & fingerprints ---------- */
  function normalizeDOI(s) {
    return String(s || "").toLowerCase().trim()
      .replace(/^https?:\/\/(dx\.)?doi\.org\//, "")
      .replace(/^doi:\s*/, "")
      .replace(/\s+/g, "");
  }
  function normalizeTitle(s) {
    return String(s || "").toLowerCase()
      .replace(/[^a-z0-9 ]/g, " ").replace(/\s+/g, " ").trim();
  }
  function fnv1a(str) {
    let h = 0x811c9dc5;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h.toString(16).padStart(8, "0");
  }
  function recordFingerprint(r) {
    return [normalizeDOI(r.doi), normalizeTitle(r.title)].join("|");
  }
  function poolFingerprint(records) {
    const key = records.map(recordFingerprint).sort().join("\n");
    return fnv1a(key) + "-" + records.length;
  }

  /* ---------- WoS Plain Text, Full Record parser ---------- */
  function parseWosText(text) {
    const lines = String(text || "").replace(/\r/g, "").split("\n");
    const records = [];
    let cur = null, tag = null;
    for (const line of lines) {
      if (line.startsWith("FN ") || line.startsWith("VR ") || line === "") continue;
      if (line.startsWith("ER")) {
        if (cur) records.push(cur);
        cur = null; tag = null; continue;
      }
      if (line.startsWith("EF")) break;
      if (line[0] === " " && line[1] === " " && line[2] === " ") {
        if (cur && tag) cur[tag] += " " + line.slice(3).trim();
      } else if (/^[A-Z0-9]{2} /.test(line)) {
        tag = line.slice(0, 2);
        const val = line.slice(3).trim();
        if (tag === "PT") cur = {};
        if (cur) cur[tag] = cur[tag] ? cur[tag] + " " + val : val;
      }
    }
    return records.map(r => ({
      title: r.TI || "",
      year: /^\d{4}$/.test(r.PY || "") ? Number(r.PY) : null,
      journal: r.SO || "",
      doi: normalizeDOI(r.DI),
      doc_type: r.DT || "",
      authors: r.AU || "",
      abstract: r.AB || "",
      author_keywords: r.DE || "",
      keywords_plus: r.ID || "",
      addresses: r.C1 || ""
    }));
  }

  /* ---------- CSV parser (quoted fields, embedded commas/newlines) ---------- */
  function parseCSV(text) {
    const rows = [];
    let row = [], cell = "", quoted = false;
    const s = String(text || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    for (let i = 0; i < s.length; i++) {
      const ch = s[i];
      if (quoted) {
        if (ch === '"' && s[i + 1] === '"') { cell += '"'; i++; }
        else if (ch === '"') quoted = false;
        else cell += ch;
      } else if (ch === '"') quoted = true;
      else if (ch === ",") { row.push(cell); cell = ""; }
      else if (ch === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += ch;
    }
    if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
    if (!rows.length) return [];
    const head = rows[0].map(h => h.trim().replace(/^\uFEFF/, ""));
    return rows.slice(1).filter(r => r.some(c => c.trim() !== ""))
      .map(r => {
        const o = {};
        head.forEach((h, i) => { o[h] = (r[i] || "").trim(); });
        return o;
      });
  }

  const FIELD_ALIASES = {
    title: ["Title", "TI", "Article Title", "文献标题"],
    year: ["Year", "PY", "Publication Year", "出版年"],
    journal: ["Journal", "SO", "Source", "期刊"],
    doi: ["DOI", "DI", "Digital Object Identifier"],
    abstract: ["Abstract", "AB", "摘要"],
    author_keywords: ["Author Keywords", "DE", "Keywords", "作者关键词"],
    authors: ["Authors", "AU", "作者"],
    doc_type: ["Document Type", "DT"]
  };
  function normalizeRow(o) {
    const out = {};
    for (const [field, aliases] of Object.entries(FIELD_ALIASES)) {
      out[field] = "";
      for (const a of aliases) if (o[a] !== undefined && o[a] !== "") { out[field] = String(o[a]); break; }
    }
    out.year = /^\d{4}$/.test(out.year.trim()) ? Number(out.year.trim()) : null;
    out.doi = normalizeDOI(out.doi);
    return out;
  }

  function isCitationReport(text) {
    return /Citation Report|Times Cited|Average per Item|Sum of the Times Cited/i.test(String(text || "").slice(0, 4000));
  }

  function importFile(name, text) {
    const lower = (name || "").toLowerCase();
    let raw;
    let format;
    if (isCitationReport(text)) {
      return { error: "This looks like a WoS Citation Report, not a record export. Export 'Plain Text, Full Record' instead." };
    }
    if (lower.endsWith(".ris")) {
      return { error: "RIS is not supported yet. In Web of Science, choose 'Plain Text, Full Record' (.txt) — it has the most fields — or export CSV." };
    }
    if (lower.endsWith(".txt")) {
      raw = parseWosText(text);
      format = "WoS Plain Text";
    } else {
      raw = parseCSV(text).map(normalizeRow);
      format = "CSV";
    }
    const parsed = raw.filter(r => r.title || r.doi);
    if (!parsed.length) return { error: "No records found. Check the file format (WoS .txt or CSV)." };
    const { unique, duplicates } = dedupe(parsed);
    const numbered = unique.map((r, i) => Object.assign({ rec_id: "R" + String(i + 1).padStart(3, "0") }, r));
    return {
      format, records: numbered,
      validation: {
        rawCount: parsed.length,
        uniqueCount: numbered.length,
        duplicates,
        missingAbstract: numbered.filter(r => !r.abstract).length,
        missingDoi: numbered.filter(r => !r.doi).length,
        fingerprint: poolFingerprint(numbered)
      }
    };
  }

  function dedupe(records) {
    const seen = new Set(), unique = [];
    let duplicates = 0;
    for (const r of records) {
      const d = normalizeDOI(r.doi), t = normalizeTitle(r.title);
      const key = d || (t.length > 15 ? t : "");
      if (key && seen.has(key)) { duplicates++; continue; }
      if (key) seen.add(key);
      unique.push(r);
    }
    return { unique, duplicates };
  }

  /* ---------- highlighting ---------- */
  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function compileKeywords(list) {
    const terms = (list || []).map(t => String(t).trim()).filter(Boolean)
      .sort((a, b) => b.length - a.length);
    if (!terms.length) return null;
    const re = terms.map(t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
    return new RegExp("(" + re + ")", "gi");
  }
  function highlight(text, keywords) {
    const re = compileKeywords(keywords);
    const safe = escapeHtml(text);
    if (!re) return safe;
    return safe.replace(re, "<mark>$1</mark>");
  }
  function matchedKeywords(text, keywords) {
    const re = compileKeywords(keywords);
    if (!re) return [];
    const found = new Set();
    let m;
    while ((m = re.exec(String(text || ""))) !== null) found.add(m[0].toLowerCase());
    return Array.from(found);
  }

  /* ---------- agreement & kappa ---------- */
  function kappa(a, b) {
    const x = Array.from(a), y = Array.from(b), n = x.length;
    if (n === 0) return NaN;
    const labels = Array.from(new Set(x.concat(y))).sort();
    const po = x.filter((v, i) => v === y[i]).length / n;
    const pe = labels.reduce((s, l) => s + (x.filter(v => v === l).length / n) * (y.filter(v => v === l).length / n), 0);
    return pe >= 1 ? NaN : (po - pe) / (1 - pe);
  }
  function agreementReport(labelsA, labelsB, records) {
    const A = labelsA || {}, B = labelsB || {};
    const ids = (records || []).map(r => r.rec_id)
      .filter(id => A[id] && B[id] && A[id].decision && B[id].decision);
    const a = ids.map(id => A[id].decision), b = ids.map(id => B[id].decision);
    const confusion = {};
    for (const d of DECISIONS) { confusion[d] = {}; for (const e of DECISIONS) confusion[d][e] = 0; }
    ids.forEach((_, i) => { if (confusion[a[i]] && confusion[a[i]][b[i]] !== undefined) confusion[a[i]][b[i]]++; });
    const pair = ids.filter(id => ["Include", "Exclude"].includes(A[id].decision) && ["Include", "Exclude"].includes(B[id].decision));
    const n3 = ids.length, n2 = pair.length;
    const agree = n3 ? a.filter((v, i) => v === b[i]).length / n3 : NaN;
    const k3 = kappa(a, b);
    const k2 = kappa(pair.map(id => A[id].decision), pair.map(id => B[id].decision));
    const disagreements = ids.filter(id => A[id].decision !== B[id].decision);
    const unclear = ids.filter(id => A[id].decision === "Unclear" || B[id].decision === "Unclear");
    return {
      nBoth: n3, nIncExc: n2, agreement: agree,
      kappa3: k3, kappaIncExc: k2, confusion,
      disagreements, unclear,
      unbalanced: n3 > 0 && (() => {
        const inc = a.filter(v => v === "Include").length / n3;
        const binc = b.filter(v => v === "Include").length / n3;
        return inc < 0.1 || inc > 0.9 || binc < 0.1 || binc > 0.9;
      })()
    };
  }

  /* ---------- TS query generation (offline template + syntax checker) ---------- */
  function generateTsOffline(question) {
    const q = String(question || "").trim();
    const stop = new Set(["the", "a", "an", "of", "in", "on", "for", "and", "or", "to", "with", "how", "does", "do", "is", "are", "what", "effect", "impact", "relationship"]);
    const words = q.toLowerCase().replace(/[^a-z0-9\s-]/g, " ").split(/\s+/)
      .filter(w => w.length > 3 && !stop.has(w));
    const uniq = Array.from(new Set(words)).slice(0, 6);
    const concepts = uniq.length ? uniq : ["ecology", "biodiversity"];
    const half = Math.ceil(concepts.length / 2);
    const groupA = concepts.slice(0, half), groupB = concepts.slice(half);
    const grp = xs => "(" + xs.map(x => x + "*").join(" OR ") + ")";
    // WoS standard: ONE TS= + outer parentheses wrapping the whole boolean expression.
    // Two concepts -> double parentheses: TS=((A OR B) AND (C OR D)).
    const ts = groupB.length ? "TS=(" + grp(groupA) + " AND " + grp(groupB) + ")" : "TS=" + grp(groupA);
    return {
      concepts, synonyms: concepts.map(c => [c]),
      ts,
      note: "Offline template: keyword-level draft only. Review concepts, add synonyms and controlled vocabulary in Web of Science, and check the hit count before exporting."
    };
  }

  function checkTsSyntax(ts) {
    const s = String(ts || "").trim();
    const issues = [];
    if (!/^TS\s*=/.test(s)) issues.push("Start with TS= (Web of Science Topic Search).");
    const bal = (o, c) => {
      let d = 0;
      for (const ch of s) { if (ch === o) d++; else if (ch === c) d--; if (d < 0) return false; }
      return d === 0;
    };
    if (!bal("(", ")")) issues.push("Parentheses are not balanced.");
    if ((s.match(/"/g) || []).length % 2 !== 0) issues.push("Quotes are not balanced.");
    const badTags = s.match(/\b[A-Z]{2}=/g) || [];
    for (const t of badTags) if (!["TS=", "TI=", "AB=", "AK="].includes(t)) issues.push("Check field tag " + t + " (common: TS, TI, AB, AK).");
    if (/\bNEAR\b/.test(s) && !/\bNEAR\/[0-9]+\b/.test(s)) issues.push("NEAR should specify proximity, e.g. NEAR/5.");
    // Top-level groups (AND/OR/NOT outside parentheses/quotes):
    // either the whole expression sits in ONE outer pair of parentheses (WoS standard double parens,
    // e.g. TS=((A OR B) AND (C OR D))), OR every top-level group carries its own field tag.
    const segs = [];
    let depth = 0, inQ = false, start = 0;
    for (let i = 0; i < s.length; i++) {
      const ch = s[i];
      if (ch === '"') { inQ = !inQ; continue; }
      if (inQ) continue;
      if (ch === "(") { depth++; continue; }
      if (ch === ")") { depth--; continue; }
      if (depth === 0 && /[A-Za-z]/.test(ch) && (i === 0 || !/[A-Za-z0-9_]/.test(s[i - 1]))) {
        const m = /^(AND|OR|NOT)\b/i.exec(s.slice(i));
        if (m) {
          segs.push(s.slice(start, i));
          i += m[0].length - 1;
          start = i + 1;
        }
      }
    }
    segs.push(s.slice(start));
    const untagged = segs.find(seg => seg.trim() && !/^\s*[A-Z]{2,4}\s*=/.test(seg));
    if (untagged) issues.push("Wrap the whole expression in an outer pair of parentheses (WoS standard), e.g. TS=((A OR B) AND (C OR D)), or repeat TS= before every group. Untagged group: " + untagged.trim().slice(0, 36));
    // Exact quotes disable WoS lemmatization; all-quoted with no truncation loses plurals
    if ((s.match(/"[^"]+"/g) || []).length >= 4 && !s.includes("*")) {
      issues.push("Exact quotes disable WoS stemming: all-quoted with no * truncation may miss plurals (e.g. \"bird community\" misses \"bird communities\").");
    }
    return { ok: issues.length === 0, issues };
  }

  /* ---------- CSV export ---------- */
  function toCSV(rows, columns) {
    const cols = columns || (rows.length ? Object.keys(rows[0]) : []);
    const esc = v => {
      const s = String(v == null ? "" : v);
      return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    return [cols.join(",")].concat(rows.map(r => cols.map(c => esc(r[c])).join(","))).join("\n");
  }

  const api = {
    COLUMNS, DECISIONS, normalizeDOI, normalizeTitle, fnv1a, recordFingerprint, poolFingerprint,
    parseWosText, parseCSV, normalizeRow, isCitationReport, importFile, dedupe,
    escapeHtml, compileKeywords, highlight, matchedKeywords,
    kappa, agreementReport, generateTsOffline, checkTsSyntax, toCSV
  };
  root.LitCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
