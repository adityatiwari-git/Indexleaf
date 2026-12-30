# Indexleaf Review Workspace — Progress Checklist

Branch: `feature/review-workspace` (based on `origin/main` at `2e0ffa5`)

## Completed in this run
- [x] Inspected repo state, branches, merged PRs (#1–#4), `README.md`, `ANTIGRAVITY.md`, `deploy/README.md`, migrations, and existing tests.
- [x] Built pure review domain engine (`app/js/review-model.js`): setup/criteria history, search logs, provenance-preserving dedup, two-stage screening with undo/invalidation, evidence table + custom/computational fields, study linking, PRISMA 2020 count reconciliation, SVG/text diagram, CSV/backup exports, backup ID remapping, and reproducible fictional demo review.
- [x] Built additive Django backend (`backend/models.py`, `backend/migrations/0003_reviews.py`, `backend/reviews.py`, `backend/urls.py`, `backend/templates/review_report.html`): ownership-scoped CRUD, isolated optimistic `revision` conflict (`409`), backup restore remapping, server-side PRISMA counts & SVG, and Pro preview printable HTML report.
- [x] Added provider hit totals & partial flags in `backend/discovery.py` (`search_with_meta()`) and `backend/api.py`, preserving `search()` backwards compatibility.
- [x] Built Reviews UI (`app/js/reviews.js`, `app/js/review-actions.js`, `app/style/reviews.css`), added shared motion tokens + `prefers-reduced-motion` in `app/style/library.css`, linked into `app/index.html`, `app/js/library.js`, `app/js/account.js`, `app/js/discovery.js`, and `app/js/main.js`.
- [x] Added tests: `tests/reviews.test.js` (8 tests, including 12→2→10→3→7→1→6→2→4/3 + undo acceptance scenario) and `backend/test_reviews.py` (5 Django test methods).
- [x] Added minimal GitHub Actions CI workflow (`.github/workflows/test.yml`).
- [x] All `52/52` JavaScript tests pass (`node --test`) and all Python files pass `py_compile`.
- [x] Verified Reviews UI in Chromium via disposable preview harness (no Django DB): all 5 tabs, PRISMA 2020 SVG, Evidence sticky column & toggles, `1280px` & `360px` viewports with zero horizontal overflow and zero console errors. Fixed `a.btn` alignment/underline, `Complete` badge wrapping, PRISMA SVG padding & reason wrapping (JS + Python), and `By source` chart label readability; re-verified all 4 fixes in Chromium.
- [x] Hardened `backend/reviews.py` (`updated_at=timezone.now()` on atomic update, reject `bool` revision, enforce `len(key) <= 60`).
- [x] Updated `README.md` and `ANTIGRAVITY.md` with walkthrough, data model, action→API→DB map, and worked PRISMA count example.

## Blocked / Pending verification outside this VM
- [ ] `python run.py check`, `makemigrations --check --dry-run`, `migrate`, and `python run.py test` (blocked in this VM because outbound PyPI access is disabled and Django/DRF are not preinstalled). Run on Windows or via GitHub Actions PR CI.
- [ ] Live PostgreSQL migration/test run (`INDEXLEAF_DB_NAME`) and live external PubMed/Crossref/OpenAlex API smoke check.
- [ ] Windows laptop end-to-end check (`Start-Indexleaf.bat` / `python run.py`).

## Future work (intentionally left off)
- Real payment processing / live subscriptions (Pro remains a local Django-group preview).
- Shared team workspaces, automated AI screening judgements, OCR for scanned PDFs, and cloud deployment.
