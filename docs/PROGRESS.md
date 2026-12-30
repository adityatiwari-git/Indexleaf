# Indexleaf Review Workspace — Progress Checklist

Branch: `feature/review-workspace` (based on `origin/main` at `2e0ffa5`)

## Completed
- [x] Inspected repo state, branches, merged PRs (#1–#4), `README.md`, `ANTIGRAVITY.md`, `deploy/README.md`, migrations, and existing tests.
- [x] Built pure review domain engine (`app/js/review-model.js`): setup/criteria history, search logs, provenance-preserving dedup, two-stage screening with undo/invalidation, evidence table + custom/computational fields, study linking, PRISMA 2020 count reconciliation, SVG/text diagram, CSV/backup exports, backup ID remapping, and reproducible fictional demo review.
- [x] Built additive Django backend (`backend/models.py`, `backend/migrations/0003_reviews.py`, `backend/reviews.py`, `backend/urls.py`, `backend/templates/review_report.html`): ownership-scoped CRUD, isolated optimistic `revision` conflict (`409`), backup restore remapping, server-side PRISMA counts & SVG, and Pro preview printable HTML report.
- [x] Added provider hit totals & partial flags in `backend/discovery.py` (`search_with_meta()`) and `backend/api.py`, preserving `search()` backwards compatibility.
- [x] Built Reviews UI (`app/js/reviews.js`, `app/js/review-actions.js`, `app/style/reviews.css`), added shared motion tokens + `prefers-reduced-motion` in `app/style/library.css`, linked into `app/index.html`, `app/js/library.js`, `app/js/account.js`, `app/js/discovery.js`, and `app/js/main.js`.
- [x] Added minimal GitHub Actions CI workflow (`.github/workflows/test.yml`); run `52760894491` passed on `3329266` (`check`, `makemigrations --check --dry-run`, `migrate`, `python run.py test`, `node --test`).
- [x] Correctness & reliability audit fixes (with failing regression tests written first in `tests/reviews-audit.test.js`):
  1. **Undo snapshots (`app/js/review-model.js`, `backend/reviews.py`):** Capture full `prevState` (`taDecision`, `retrievalStatus`, `ftDecision`, `ftReason`, `ftNote`, `screenNotes`, `reviewFlag`, `studyId`, `duplicateOf`, `duplicateReason`, `duplicateConfirmed`) on dedup/screening/retrieval changes; restore complete state on Undo, keep full audit history (`undone: true` + `stage: "undo"` entry), and remap `prevState` IDs / `from`+`to` duplicate refs / `undoneEntryId` on both client and server backup restore.
  2. **Per-review serialized save queue (`app/js/review-actions.js`):** Track monotonic `localSeq`/`sentSeq` and `generation` token per state so rapid edits never submit duplicate revisions, earlier server responses never overwrite newer local edits, reloaded/switched reviews ignore stale responses, and `.rev-save` accurately shows `Saving…` / `Saved` / `Not saved · Retry` / `Conflict · Not saved` (including during `quiet` evidence cell edits).
  3. **Shared screening queue (`app/js/review-model.js`, `app/js/reviews.js`, `app/js/review-actions.js`):** Extracted single `screeningQueue()` helper used by both rendered UI and keyboard shortcuts; excluded `unavailable` reports from full-text `pending`/`include`/`exclude`/`unsure` filters, added `reportsRetrievalPending` to the `Screening` tab badge and `flow.ids.ftPending`.
  4. **Save-checked `rev-find-online` (`app/js/review-actions.js`):** Check actual save return value before closing dialog or notifying success; preserve pending import payload per dialog so retries after failure do not re-import library papers or duplicate review search runs.
  5. **Flow parity & reporting clarity (`app/js/review-model.js`, `backend/reviews.py`, `backend/templates/review_report.html`):** Added `taScreenedDecided` / `ftScreenedDecided` to Python `compute_flow` and JS `computeFlow` (`4 scenarios × 22 fields = 100% identical`), and explicitly distinguished decided counts from records awaiting screening/decision in PRISMA text, SVG, and printable HTML report.
- [x] Verified `58/58` JavaScript tests pass (`node --test`), all Python modules pass `py_compile`, and Chromium UI check via static preview harness passed all audit checks (`Bug 3` pending vs unavailable filter, `Bug 1` exclude linked report + undo → `4 reports / 3 studies` + intact study badge, PRISMA SVG decided/awaiting text, zero console errors).

## Pending verification outside this VM
- [ ] Live Django-backed browser test (`python run.py` + real SQLite DB in a browser; Django/DRF cannot be installed in this VM because outbound PyPI access is blocked).
- [ ] Live PostgreSQL migration/test run (`INDEXLEAF_DB_NAME`) and live external PubMed/Crossref/OpenAlex API smoke check.
- [ ] Windows laptop end-to-end check (`Start-Indexleaf.bat` / `python run.py`).

## Future work (intentionally left off)
- Real payment processing / live subscriptions (Pro remains a local Django-group preview).
- Shared team workspaces, automated AI screening judgements, OCR for scanned PDFs, and cloud deployment.
