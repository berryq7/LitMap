# LitMap — Single Source of Truth (CLAUDE.md)

**STRICT AI DIRECTIVE:** This file overrides `SPEC_en.md`, `SPEC_zh.md`, meeting notes, and all legacy Python files (`litmap_v0.2/app.py`, `litmap_v0.2/litmap/`, `litmap_v0.2/pages/`, `litmap_v0.2/tests/`). Ignore legacy Python code except as a reference for library usage; never copy its hardcoded domain logic.

---

## 1. Current Phase & Scope Gate

- **Phase 1 (DONE, FROZEN):** Pure-frontend single-user screening closed loop (Zones A/B/C complete, 29/29 golden tests passing, `LitMap.html` standalone). Do NOT redo or restyle it.
- **Phase 2A (ACTIVE NOW):** Invite-code collaborative blind screening on a FastAPI backend.
- **Phase 2B (NOT STARTED — do not build, scaffold, or mention):** Hosted API-key proxy, research-strategy Agent, literature-map / discovery Agent, reports.
- **DEFERRED until after Phase 2:** Visual / topography redesign (Calm Academic Aesthetic, 8-step top stepper, presentation map polish) and full-site copy polish. Keep the current lilac / dusty-purple palette (`#f7f4f8` bg, `#8b6aa8` accent) and layout intact.
- Complete one step, report back, and wait for the go-ahead before the next.

## 2. Tech Stack & Hard Constraints

- **Backend:** FastAPI (Python) + `uvicorn`, SQLite via stdlib `sqlite3` (zero external DB service). One process serves both the REST/SSE API and the static frontend on a single port.
- **Frontend:** Existing `web/index.html`, `web/styles.css`, `web/js/*.js` (vanilla JS, no framework). Keep all DOM IDs, `data-*` attributes, Chinese labels, and the lilac palette unchanged.
- **Build:** Run `python3 web/build.py` after any edit in `web/` to compile standalone `LitMap.html`.
- **Offline fallback (MANDATORY):** `LitMap.html` must still run when double-clicked (`file://`) with zero server, in local single-user mode using `localStorage` (`litmap_projects_v1`). Backend mode is additive, selected when the app is served by FastAPI. Never break this.
- **Regression Gate:** All 29 tests in `web/tests/golden.html` (`LitMap_golden_tests.html`) must pass after every code change, plus backend tests in `server/tests/` (pytest).
- **Security:** API keys live ONLY in server environment variables; never in frontend code, `localStorage`, exported project JSON/CSV, or git. `.gitignore` must block `.env` and any key files. Keep offline-template search-strategy fallback.

## 3. Locked Core Scope (8-Step Workflow, unchanged)

1. Project Setup: Create/switch/delete project, JSON backup export/import.
2. AI Search Strategy Assistant: Offline-template default; optional user-entered API key (memory only) in local mode; zero-config backend-hosted keys are Phase 2B. Sends only research question, never literature records.
3. Import Literature Pool: WoS Plain Text (.txt) & CSV, DOI+Title dedup, missing-abstract count, pool fingerprint hash.
4. Screening Rules: Custom highlight keywords & inclusion/exclusion criteria (zero hardcoded domain rules).
5. Blind Screening (A/B): Independent A and B storage, UI-enforced blinding, single-reviewer CSV export/import, lock toggle.
6. Consistency & Adjudication: Agreement rate, 3-class Cohen's Kappa, Include/Exclude Kappa, confusion matrix, manual adjudication log (by / at / reason).
7. Export Results: Final screened dataset export (CSV/JSON).
8. Literature Map: PRISMA-style flow bar, publication year distribution, keyword hit frequency (static only in Phase 2A; Agent discovery is 2B).

## 4. Decision Log (Settled)

- **[Settled] AI Role Boundary:** AI only helps generate search queries (and in 2B, discover patterns). AI never acts as a 3rd screener and never auto-labels papers. All inclusion/exclusion decisions are human.
- **[Settled] Backend Stack:** FastAPI + SQLite. Chosen because 2B Agent tools (co-occurrence, clustering, plotting, DOI verification) are Python-native and prior v0.2 used Python.
- **[Settled] Collaboration Model:** Invite-code room + two roles, no registration/password. Initiator (also Screener A) owns the project; Participant (Screener B) only screens. Aggregation, Kappa, adjudication, and Agent are initiator-only.
- **[Settled] Blinding vs Sync:** Sync project info, literature pool, criteria, per-role progress counts and lock status to all members in real time. Sync each label to the server but HIDE it from the other role until reveal. **Blinding MUST be enforced server-side (403 on the other role's label endpoint before reveal), not by frontend hiding only.** Otherwise Kappa is invalidated by anchoring.
- **[Settled] No CRDT/OT needed:** A label is keyed by `(record_id, role)`; A and B never write the same cell. Same-role multi-device conflict uses last-write-wins by timestamp. Progress sync uses polling or SSE.
- **[Settled] Out of Scope (Do Not Build):** RIS parsing, full account/registration system, CRDT/OT collaborative editing, complex statistical sub-group charts, Agent, hosted key proxy, visual redesign.

## 5. Data Contract (FIXED NOW for 2B — do not change later)

Final included set export, one object per record:
`rec_id, title, abstract, year, journal, doi, author_keywords, final_decision, arbitration_reason`
Never drop `abstract` or `author_keywords`; the 2B Agent needs them for co-occurrence and direction finding.

## 6. Phase 2A Task List (collaborative blind screening)

- [ ] **2A-1 Backend skeleton:** `server/` FastAPI app + SQLite schema (`projects`, `members`, `records`, `criteria`, `labels`, `arbitration`, `rooms`), health endpoint, static-file mount for `LitMap.html`, `server/requirements.txt`, `.gitignore`.
- [ ] **2A-2 Rooms & roles:** Initiator creates project → server generates a random non-sequential 6–8 digit room code (with attempt rate-limiting) and an `owner` token; participant enters code + nickname → receives a `participant` token (role = B). Token stored in browser `sessionStorage`/`localStorage` under a dedicated key, never inside project data. Initiator can regenerate/revoke the code.
- [ ] **2A-3 Project & pool sync:** Create/rename/describe project, import WoS/CSV pool, edit criteria — initiator only; all members read the shared pool and criteria. Reuse the exact parsing/dedup logic from `web/js/core.js` (port to Python with parity tests, or serve the parser from the frontend to keep a single source of truth).
- [ ] **2A-4 Blind screening writes & progress sync:** Both roles write `(record_id, role) -> {decision, reason, note, at}` to the server. Both roles see real-time `labeled_count / total_count` and `locked` status (polling or SSE). Label read endpoints enforce server-side 403 for the other role before reveal.
- [ ] **2A-5 Reveal, Kappa, adjudication:** Reveal when both roles lock OR initiator clicks "Unblind". After reveal, both label sets are returned; compute agreement rate, 3-class Kappa, Include/Exclude Kappa, confusion matrix using the existing `core.js` math (unchanged, guarantees parity with the 29 golden tests). Adjudication (decision / by / reason / at) is initiator-only and persisted server-side.
- [ ] **2A-6 Home entry & offline fallback:** Home view offers "Create Project" and "Join with Invite Code". Local/offline mode remains fully usable when `LitMap.html` is opened directly via `file://`, with no backend.
- [ ] **2A-7 Tests:** Backend pytest suite covering room code, role authorization, server-side blinding (403 before reveal), reveal, label parity, and final included-set contract. Re-run `web/tests/golden.html` (29/29) and `python3 web/build.py` after every change.

**Rule:** Do NOT start 2B (hosted keys, Agent, literature-map discovery) or any visual/copy overhaul in this sprint. Report exactly what changed and the test results after each step, then STOP and wait for the go-ahead.
