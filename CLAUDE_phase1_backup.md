LitMap — Single Source of Truth (CLAUDE.md)

STRICT AI DIRECTIVE: This file overrides SPEC_en.md, SPEC_zh.md, meeting notes, and all legacy Python files (app.py, litmap/, pages/, tests/). Ignore legacy Python code completely to save tokens. Follow the Phase Gate rules below strictly.

1. Tech Stack & Hard Constraints (DO NOT CHANGE)

• Architecture: Zero-backend static frontend (web/index.html, web/styles.css, web/js/core.js, web/js/store.js, web/js/llm.js, web/js/demo.js, web/js/app.js).
• Build Command: Run python3 web/build.py after any edit in web/ to compile standalone LitMap.html.
• Runtime: Must run cleanly when double-clicked directly (file:// protocol) with zero server setup.
• Storage & Security: Persist project data in localStorage + JSON export/import. Never write API keys into localStorage or exported project JSON/CSV files, and do NOT embed built-in keys in web/js/llm.js or LitMap.html in Phase 1 (keys are only entered by the user in memory, or hosted on the backend in Phase 2).
• Regression Gate: All 29 tests in web/tests/golden.html (LitMap_golden_tests.html) must pass after every code change.

2. Locked Core Scope (8-Step Workflow)

1. Project Setup: Create/switch/delete project, JSON backup export/import.
2. AI Search Strategy Assistant: Offline-template default plus optional user-entered API key (memory only) for DeepSeek / Qwen / Kimi / OpenAI. Sends only research question, never literature records. Zero-config model selector is DEFERRED to Phase 2.
3. Import Literature Pool: WoS Plain Text (.txt) & CSV import, DOI+Title deduplication, missing-abstract count, pool fingerprint hash.
4. Screening Rules: Custom highlight keywords & inclusion/exclusion criteria (zero hardcoded domain rules).
5. Blind Screening (A/B): Independent A and B storage, UI-enforced blinding, single-reviewer CSV export/import, lock toggle.
6. Consistency & Adjudication: Agreement rate, 3-class Cohen's Kappa, Include/Exclude Kappa, confusion matrix, manual adjudication log with reason & timestamp.
7. Export Results: Final screened dataset export (CSV/JSON).
8. Literature Map: PRISMA-style flow bar, publication year distribution, keyword hit frequency.

3. Decision Log (Settled Conflicts from Other AIs)

• [Settled] AI Role Boundary: AI only helps generate search queries in Step 2. AI never acts as a 3rd screener or auto-labels papers.
• [Revised / DEFERRED to Phase 2] Model UX: Do NOT embed API keys in web/js/llm.js or LitMap.html. The standalone HTML will leave this computer (shared with teammates, submitted to the instructor, or demoed), so any built-in key would be publicly exposed and abused. Phase 1 keeps the offline-template default plus optional user-entered key (memory only). Zero-config model access via backend-hosted keys, plus all Agent / literature-map discovery features, belong to Phase 2 and are out of scope for Phase 1.
• [Settled] No Backend / No Python App in Phase 1: Backend key proxy and Agent belong to Phase 2. Legacy app.py and screening.py are reference-only; never copy hardcoded domain logic from screening.py.
• [Settled] Out of Scope (Do Not Build): RIS file parsing (guide users to export WoS Plain Text instead), server authentication, complex statistical sub-group charts.

4. Phase Gate Plan (4-Hour Sprint)

PHASE SCOPE (read first): This sprint = Phase 1 ONLY = finish and polish the screening closed loop (Zone A + Zone B keyboard shortcuts, sample topics, status toast + Zone C functional UX fixes). Phase 2 (backend key proxy, Agent, literature-map discovery / reports) has NOT started; do not build, scaffold, or mention it. Complete one zone, report back, and wait for the go-ahead before the next zone.

ZONE A — Stabilize the Stool (Hours 1–2 | ACTIVE NOW)

Rule for Claude: Fix bugs ONLY. Do NOT redesign CSS or build Zone B features until every bug below is checked off.
• [ ] Bug 1 (Dead-End Empty State in Blind Screening): In Step 5 (Manual Blind Screening A/B), after all records have been labeled, clicking the "未标注" (Unlabeled) filter view shows an empty-state message ("当前视图没有记录") and hides or blocks the filter tabs / navigation controls so the user gets trapped and cannot return to "全部" (All) or "已标注" (Labeled).
	• Fix: Always keep the view filter bar ("全部 / 已标注 / 未标注") visible and clickable even when 0 records match, and include a clear one-click "查看全部记录" (View All Records) button inside the empty-state view.
• [ ] Edge-Case Check: Verify all empty states (clicking Steps 3–8 before importing papers), page refresh persistence (localStorage), and demo data end-to-end run without console errors.

ZONE B — "Backrest" Features (Hour 3 | LOCKED UNTIL ZONE A IS DONE)

Rule for Claude: Only implement these after Zone A is verified.
• [DEFERRED to Phase 2 — skip in Phase 1] Built-In Model Selector: requires backend-hosted keys (see Decision Log). Do not implement BUILT_IN_KEYS in the frontend.
• [ ] Keyboard Shortcuts in Screening: Pressing I (Include), E (Exclude), or M (Maybe) tags the active paper and advances smoothly to the next item (disabled when typing inside text inputs).
• [ ] One-Click Sample Topics: Clickable sample research-question chips in Step 2 so demos work with one click.
• [ ] Status Toast Feedback: Subtle non-blocking confirmation popups ("已保存", "已导出", "已复制") so users know actions succeeded.

ZONE C — Functional UX Fixes (CURRENT ZONE)

Rule for Claude: Implement the functional / affordance UX fixes enumerated in the current prompt (app.js, llm.js, and minimal CSS for affordance only). Preserve DOM IDs, data-* attributes, existing Chinese UI labels, core.js / store.js contracts, and the existing lilac / dusty-purple palette (#f7f4f8 bg, #8b6aa8 accent). Do NOT do a visual/topography overhaul in this sprint: layout/spacing/theme restructuring is DEFERRED until after Phase 2 (when all pages exist), so it is done once. Run web/tests/golden.html (all 29 must pass) and python3 web/build.py after every code change.

• [DEFERRED until after Phase 2 — do NOT do now] Visual / Topography Redesign: the former "Calm Academic Aesthetic" (#FAFAFA / #E5E7EB), 8-Step Top Progress Stepper, and Presentation-Ready Literature Map polish are postponed. Keep the current styles.css palette and layout intact; do not restyle the whole app.
• [ ] Session Restore on Reload (app.js only): Reload currently resets state to { page: "home", project: null }, so the user must re-open their project every time even though all decisions are persisted. Store { projectId, page } in sessionStorage (NOT localStorage, so closing the tab clears it) on openProject()/switchPage(); on startup, restore that project and page if it still exists, else fall back silently to home. Do NOT persist state.coder (always default to "A" to keep blind A/B); clear the session key when the project is deleted. No store.js/core.js changes.
• [ ] Remaining Zone C functional items (research-question persistence, Step 2 WoS button + 3-step guide, Step 2 next-step button, Step 4 candidate rules draft + beginner guidance, Step 6 affordance clarity) are specified in the current prompt — follow that prompt as the task list; do not add built-in keys, a backend, or Agent / literature-map discovery.
