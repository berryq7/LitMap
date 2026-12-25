# LitMap — Build Brief (AI course final project)

## Context
- Undergraduate course project (Introduction to AI), NOT commercial software.
- Target users: undergraduates doing a lightweight systematic review / evidence map.
- Goal: replace scattered Excel/Word steps with one guided web workflow.
- Motivation: author currently does each step by chatting with an LLM piece by piece, repeating context and losing results; wants a single guided flow that preserves context.

## Hard constraints (do not violate)
1. **AI is an advisor, never a decision-maker.** No LLM classification of Include/Exclude. Only a human click creates a label.
2. **No hardcoded domain logic.** No fixed coffee/birds/species branches. All screening criteria and highlight terms are user-defined free text.
3. Fixed generic decision set only: `Include` / `Exclude` / `Unclear (needs full text)`.
4. **Blind independent dual screening**: coder A and coder B share one record pool but have separate label stores; neither sees the other's labels while screening.
5. Persistence: browser `localStorage` only, no backend database (course simplification; disclose in demo).

## Pages / flow (in order)
1. **Home — Projects**: create / open a project; restore saved progress.
2. **AI Search Strategy Assistant**: input = research question; output = decomposed core concepts, synonyms, copy-ready WoS `TS=(...)` query, plus "reference only, verify manually" notice. User copies query, runs it on Web of Science themselves, exports records.
3. **New Project — Import pool**: upload WoS export (CSV / RIS); parse DOI, title, abstract, year, journal.
4. **Criteria setup**: user defines inclusion/exclusion criteria (free text) and highlight keywords (optionally AI-recommended). Generic decision options fixed as above.
5. **Screening**: switch between Coder A and Coder B; shared pool, independent labels, blind to each other; title/abstract highlighted by configured keywords; clickable DOI link to original; labels saved live.
6. **Agreement / Validation**: counts of agree / disagree / unclear; compute Cohen's Kappa; list disputed & unclear records for arbitration.
7. **Export**: CSV = metadata + A decision + B decision + arbitration result.
8. **Deferred / optional**: charts (year distribution, topic distribution). Not phase-1 required.

## AI call sites (max 2, both advisory)
- **Call 1 (required)**: Search-strategy assistant — concept decomposition + WoS TS query. Must state "verify manually".
- **Call 2 (optional)**: keyword recommendations from the research question.
- **Forbidden**: LLM doing Include/Exclude classification, or auto-labeling any record.
- Note: provide an offline / no-key fallback (e.g. template-based TS generation) so demo works without network or API key. Never hardcode API keys; use an env var or a user-entered key field.

## Persistence
- Store all projects, criteria, A/B labels, arbitration in `localStorage`.
- Add export/import of a project JSON file as backup (mitigates "lost on another device").

## Deliverable checklist
- [ ] TS query AI prompt + helper
- [ ] WoS CSV / RIS parser
- [ ] Custom criteria + keyword form
- [ ] Separate Coder A / B label storage (blind)
- [ ] Cohen's Kappa + agreement summary
- [ ] DOI links + disputed/unclear aggregation
- [ ] Project save / load (+ JSON backup)
- [ ] CSV export

## One-line summary for presentation
A guided web tool for undergraduate systematic reviews and evidence maps: LLM assists with search-strategy design, while customizable screening, blind dual coding with independent labels, and inter-coder agreement checks bring the fragmented spreadsheet workflow into one place.
