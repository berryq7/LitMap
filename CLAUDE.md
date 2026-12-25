# LitMap — Single Source of Truth (CLAUDE.md)

**STRICT AI DIRECTIVE:** This file overrides `SPEC_en.md`, `SPEC_zh.md`, meeting notes, and all legacy Python files (`litmap_v0.2/app.py`, `litmap_v0.2/litmap/`, `litmap_v0.2/pages/`, `litmap_v0.2/tests/`). Ignore legacy Python code except as a reference for library usage; never copy its hardcoded domain logic.

---

## 1. Current Phase & Scope Gate

- **Phase 1 (DONE, FROZEN):** Pure-frontend single-user screening closed loop (29/29 golden tests, standalone `LitMap.html`). Do NOT redo or restyle it.
- **Phase 2A (DONE, FROZEN):** Invite-code collaborative blind screening on FastAPI + SQLite (server-enforced blinding, progress sync, reveal, Kappa, adjudication). Do NOT redo it.
- **Phase 2B-1 (DONE, FROZEN):** Backend-hosted API key + Research-Strategy Agent + optional Ecology Preset Pack.
- **Phase 2B-2 (DONE, FROZEN):** Literature-map / discovery Agent (co-occurrence, clustering, DOI verification, direction report).
- **UI Quality Upgrade (ACTIVE NOW):** A genuine visual-hierarchy, typographic, icon, and Chinese-copy upgrade to remove the "cheap" look. One hot-pink accent with a Pink Noir dark theme (default) and a light theme; keep all hard contracts (DOM IDs, data-*, core.js contracts, offline fallback, key red lines, regression gates). No new features, no backend/Agent/algorithm changes, only brief transitions on user action.
- Complete one step, report back, and wait for the go-ahead before the next.

## 2. Tech Stack & Hard Constraints

- **Backend:** FastAPI (Python) + `uvicorn` + SQLite (`sqlite3`, stdlib), extended from Phase 2A. One process serves REST/SSE API + static frontend on a single port.
- **Frontend:** Existing `web/index.html`, `web/styles.css`, `web/js/*.js` (vanilla JS). Keep all DOM IDs, `data-*` attributes, Chinese UI labels, and the lilac palette unchanged.
- **Build:** Run `python3 web/build.py` after any edit in `web/`.
- **Offline fallback (MANDATORY):** `LitMap.html` must still run via `file://` with zero server in local single-user mode (`localStorage` key `litmap_projects_v1`) using the offline-template search strategy. Backend mode is additive. Never break this.
- **Regression Gate:** All 29 tests in `web/tests/golden.html`, `pytest server/tests`, and `python3 web/build.py` must pass after every change.
- **Security:** One shared team API key lives ONLY in server `.env` (env var), blocked by `.gitignore`; never in frontend, `localStorage`, exported JSON/CSV, or git. Enforce a hard usage cap (daily call / spend limit) and simple rate limiting. Server sends ONLY the research question (and preset terms) to the LLM — never literature records in the search-strategy step.

## 3. Locked Core Scope (8-Step Workflow, unchanged)

1. Project Setup (+ Phase 2A invite-code collaboration).
2. AI Search Strategy Assistant: **Zero-config backend-hosted model** (default), offline-template fallback.
3. Import Literature Pool: WoS Plain Text (.txt) & CSV, DOI+Title dedup, missing-abstract count, pool fingerprint.
4. Screening Rules: Custom criteria (zero hardcoded domain rules).
5. Blind Screening (A/B): Server-enforced blinding.
6. Consistency & Adjudication: Agreement, 3-class Kappa, Include/Exclude Kappa, confusion matrix, adjudication log.
7. Export Results (+ fixed final included-set contract).
8. Literature Map: PRISMA flow, year distribution, keyword hit frequency (static in 2B-1; Agent discovery in 2B-2).

## 4. Decision Log (Settled)

- **[Settled] AI Role Boundary:** AI only helps build search queries (2B-1) and discover patterns (2B-2). AI never acts as a 3rd screener and never auto-labels papers. All inclusion/exclusion decisions are human.
- **[Settled] Backend Stack:** FastAPI + SQLite (chosen for Python-native 2B-2 Agent tools and v0.2 reuse).
- **[Settled] Collaboration Model:** Invite-code room + two roles, no registration. Server-enforced blinding until reveal. No CRDT/OT.
- **[Settled] 2B Key Management:** ONE shared team key on the server `.env`, hard daily cap + rate limiting; one owner responsible for funding/rotation. Offline template remains as fallback for outages or exhausted quota.
- **[Settled] 2B Model:** DeepSeek as default, backend-configurable to switch to Qwen / Kimi. Agent loop uses **strict JSON output + deterministic backend tool execution + verifier**, NOT native function calling, so math and verification stay outside the LLM and model requirements stay low.
- **[Settled] 2B Ecology Preset Pack:** BUILD as an **optional toggle** (not hardcoded logic): ecology controlled vocabulary, WoS `WC=` subject limit, "species × habitat × scale × method" query templates, bird-connectivity sample data. Toggleable so the "zero hardcoded domain rules" principle is preserved.
- **[Settled] 2B Map Visualization:** Compute deterministic math (co-occurrence matrix, clustering, centrality, DOI verification) in Python on the backend; render interactive network in the frontend with ECharts. (Applies in 2B-2.)
- **[Settled] API Key Storage:** The ONE shared key lives ONLY in `server/.env` (`LITMAP_API_KEY=...`), which is gitignored. Never in `CLAUDE.md`, any `.md`, `SPEC`, README, frontend, `localStorage`, exports, or git. `.env.example` holds a placeholder only. Tests use mocks; a real key (if present in `.env`) is used only for a live smoke test behind the hard cap.
- **[Settled] Out of Scope (Do Not Build):** RIS parsing, full account/registration, CRDT/OT, complex statistical sub-group charts, 2B-2 Agent, visual redesign, full-site copy polish.

## 5. Data Contract (FIXED — do not change)

Final included set, one object per record:
`rec_id, title, abstract, year, journal, doi, author_keywords, final_decision, arbitration_reason`
Never drop `abstract` or `author_keywords`; 2B-2 Agent needs them.

## 6. Phase 2B-1 Task List

- [ ] **2B-1-1 Server key vault:** `.env` loader (python-dotenv or stdlib), `LlmClient` with configurable provider (DeepSeek default, Qwen/Kimi switchable), hard daily call/spend cap, rate limiting, `.gitignore` for `.env`, no key ever returned to frontend or written to exports.
- [ ] **2B-1-2 Research-Strategy Agent loop:** Input research question (+ optional ecology preset) → strict-JSON structured output → deterministic backend tools (concept/synonym expansion, WoS `TS=` syntax checker via `checkTsSyntax` parity, optional ecology vocabulary / `WC=` limit, hit/quality report) → verifier checks syntax & term grounding → on failure, one self-correction retry with the verifier's feedback → final TS query + verification metrics. Emit an iteration trace for demo.
- [ ] **2B-1-3 Ecology Preset Pack (optional toggle):** Controlled vocabulary, `WC=` limit, query templates, bird-connectivity sample; off by default in the UI with a clear toggle; never forced on non-ecology projects.
- [ ] **2B-1-4 Zero-config frontend wiring:** Step 2 uses backend-hosted model by default (no key paste), shows verification metrics and iteration trace; offline-template fallback still available and clearly labeled; local `file://` mode unchanged.
- [ ] **2B-1-5 Tests:** pytest for key vault (no leakage), cap/rate limit, Agent loop (strict JSON, verifier retry, syntax parity with `core.js`), ecology toggle, and offline fallback. Re-run `web/tests/golden.html` (29/29) and `python3 web/build.py`.

## 7. Phase 2B-2 Task List (Literature-Map / Discovery Agent)

- [ ] **2B-2-1 Deterministic map tools (Python backend):** consume the fixed final included set; compute co-occurrence matrix, clustering, centrality, year/journal distribution, keyword frequency; DOI verifier that checks every candidate DOI exists in the included set with matching title.
- [ ] **2B-2-2 Discovery Agent loop:** small model (DeepSeek default, switchable) plans → calls deterministic tools → proposes research-gap / direction hypotheses, each carrying a real DOI + verbatim quote receipt (`record_id` + quote) → verifier rejects any hallucinated or out-of-set DOI → ONE self-correction retry → structured JSON report + quantified hallucination metric (% of directions with verified DOI in included set).
- [ ] **2B-2-3 Frontend map & report:** render interactive network + distributions with ECharts (bundled locally, no CDN requirement) and the DOI-cited direction report; keep the existing static PRISMA/year/keyword map and `file://` offline mode intact.
- [ ] **2B-2-4 Tests & gates:** pytest for co-occurrence/clustering parity, DOI verifier rejection of out-of-set or mismatched DOIs, receipt integrity, structured JSON validity, and offline fallback. Re-run `web/tests/golden.html` (29/29), `pytest server/tests`, `python3 web/build.py`.

Rule for the UI quality upgrade: Work autonomously through A (design system + visual hierarchy), B (affordance fixes), and C (copy polish) in order; do NOT stop to ask for go-ahead. Fix any failed gate before continuing. If quota or time runs short, stop cleanly after the last green gate and report what remains. Report exactly what changed and the gate results at the end, then STOP.
