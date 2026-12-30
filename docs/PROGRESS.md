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
- [x] Merged PR #5 (`feature/review-workspace` → `main` at `f6c36ab`); `main` GitHub Actions CI run `52800373484` passed.
- [x] **Public SaaS v1.0 Phase A (`feature/saas-auth-storage`):**
  - Added additive `UserVerification` model + migration `backend/migrations/0004_email_verification.py`.
  - Added email verification (`/verify-email/resend/`, `/verify-email/<uid>/<token>/`) and password reset (`/password-reset/`, `/password-reset/done/`, `/password-reset/<uid>/<token>/`, `/password-reset/complete/`) with single-use invalidating tokens, neutral non-enumerating responses, rate limits, and optional `INDEXLEAF_REQUIRE_EMAIL_VERIFICATION` enforcement (default `False` locally so existing workflows stay frictionless).
  - Added `S3DocumentStorage` (private Cloudflare R2 / AWS S3 / B2 / MinIO adapter with safe key validation, no public URLs, lazy `boto3` import) in `backend/storage.py` and updated `backend/api.py` to check `default_storage.transactional` so external deletes run on `transaction.on_commit`.
  - Added optional SMTP & S3/R2 env config in `backend/hosted.py` and `deploy/README.md`, plus `backend/test_saas_phase_a.py`.

- [x] Merged PR #6 (`feature/saas-auth-storage` → `main` at `10a6f86`).
- [x] **Public SaaS v1.0 Phase B (`feature/saas-phase-b`):**
  - Added public landing (`/welcome/`), pricing (`/pricing/` driven directly from `backend.plans.PLANS`), and clearly labeled draft legal pages (`/terms/`, `/privacy/`).
  - Added signed-in `/account/` settings page with email verification badge, billing/plan summary, one-click full account export ZIP (`/account/export/` with `library.json` + `reviews/*.json`), and password-confirmed self-serve account deletion (`/account/delete/` with safe PDF cleanup).
  - Added provider-agnostic `Subscription` and `BillingEvent` models (`backend/migrations/0005_subscriptions.py`), `plan_for(user)` integration preserving `setplan` preview groups, and HMAC-SHA256 signed idempotent webhook endpoint (`POST /api/billing/webhook/` returning `503` when unconfigured and `403` on bad signatures).
  - Added `backend/test_saas_phase_b.py` and linked `/account/`, `/pricing/`, `/privacy/`, and `/terms/` inside `app/js/plans.js`.

- [x] Merged PR #7 (`feature/saas-phase-b` → `main` at `123250e`).
- [x] **SaaS Billing Adapters, PostgreSQL CI & Launch Checklist (`feature/saas-billing-postgres-ci`):**
  - Added signed webhook adapters & normalization in `backend/billing.py` for **Razorpay** (`X-Razorpay-Signature`), **Lemon Squeezy** (`X-Signature`), and **Paddle** (`Paddle-Signature: ts=...;h1=...`), plus validated HTTPS-only `INDEXLEAF_CHECKOUT_URL` and `INDEXLEAF_BILLING_PORTAL_URL` links on `/account/` and `/pricing/`.
  - Added real **PostgreSQL 16** verification job (`verify-postgres`) to `.github/workflows/test.yml` installing `deploy/requirements.txt` and running `check`, `migrate`, and full `python run.py test`.
  - Added `backend/test_saas_launch.py` and `docs/LAUNCH_CHECKLIST.md`.

## Remaining founder actions to go live
- [ ] Run local Windows smoke test (`python run.py migrate`, `test`, click through `/welcome/`, `/pricing/`, `/account/`, and **Reviews**).
- [ ] Provision production hosting (Render/Railway + managed PostgreSQL with daily backups), Cloudflare R2 private bucket, SMTP email, and pick one live payment provider following `docs/LAUNCH_CHECKLIST.md`.
- [ ] Legal review of draft `/terms/` and `/privacy/` templates + set `INDEXLEAF_CONTACT_EMAIL`.
- [ ] **Phase C (post-launch):** Grounded citation-backed AI helpers, OCR for scanned PDFs, normalized review tables for >5,000 records, and shared team workspaces.
