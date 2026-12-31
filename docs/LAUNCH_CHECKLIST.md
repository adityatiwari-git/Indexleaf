# Indexleaf Public SaaS Launch Checklist

Use this checklist for a private pilot and a separate paid launch. Keep public registration and paid checkout closed until the relevant checks pass.

## 1. Current features
- Core Library, PDF.js reader/text extraction, collections, search/filter/sort, duplicates, side-by-side compare, CSV/RIS/BibTeX/JSON exports.
- Systematic **Reviews workspace** (Overview/PICO/criteria history, search log & provenance-preserving dedup, two-stage screening with full-state Undo, evidence table & study linking, derived PRISMA 2020 SVG/text/CSV/JSON backups/Pro HTML report).
- Accounts with CSRF protection, isolated per-user libraries, email verification (`/verify-email/` + subtle in-app reminder), and password reset (`/password-reset/`).
- Public landing (`/welcome/`), pricing (`/pricing/`), draft legal pages (`/terms/`, `/privacy/`), and signed-in `/account/` (linked directly from the top-bar email) with full account ZIP export and atomic restore (`/account/export/`, `/account/restore/`), billing status (`/account/billing/status/`), and password-confirmed deletion with external subscription warning & `PendingDocumentDeletion` retries (`0006_reliable_storage_and_billing.py`).
- Optional **PostgreSQL 16**, **private S3 / Cloudflare R2 PDF storage** (`S3DocumentStorage`), and **SMTP email** configuration via `backend/hosted.py`.
- Provider-agnostic `Subscription` + `BillingEvent` + `CheckoutSession` (`0007` + `0008`) + `UnmatchedBillingEvent` models, unified checkout eligibility (`POST /account/billing/checkout/`, `POST /account/billing/cancel/`, durable `GET /account/billing/status/`), and signed webhook adapters for **Razorpay**, **Lemon Squeezy**, and **Paddle** (`POST /api/billing/webhook/`, including Paddle's 5-second default timestamp freshness validation).

## 2. One-time setup when you are ready to launch
1. **Pick hosting + managed PostgreSQL:**
   - Recommended starter: **Render** (using `deploy/render.yaml`) or **Railway** with a managed PostgreSQL 16 database and **daily automated backups** turned on.
   - Set `DJANGO_SETTINGS_MODULE=backend.hosted`, `DATABASE_URL`, `INDEXLEAF_SECRET_KEY` (50+ random chars), `INDEXLEAF_HOST`, and (initially) `INDEXLEAF_SIGNUP_CODE`.
2. **Set up private PDF object storage (Cloudflare R2 or AWS S3):**
   - Create a **private** bucket (no public access).
   - Install `deploy/requirements.txt` and set `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION=auto`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`.
3. **Set up transactional email (Resend, Brevo, or Postmark):**
   - Verify your custom domain (SPF/DKIM/DMARC).
   - Set `EMAIL_HOST`, `EMAIL_PORT=587`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`, and `INDEXLEAF_REQUIRE_EMAIL_VERIFICATION=1`.
4. **Pick one payment provider & configure webhooks:**
   - Keep `INDEXLEAF_BILLING_PROVIDER=preview` until you have tested a supported provider. [Lemon Squeezy has closed new store signups and will stop processing payments on March 31, 2027](https://www.lemonsqueezy.com/blog/saying-goodbye-to-lemon-squeezy). Existing stores should plan their migration.
   - For an existing Lemon Squeezy store, configure the distinct `INDEXLEAF_LEMONSQUEEZY_VARIANT_STARTER`, `_PRO` and `_RESEARCHER` IDs as described in the [deployment guide](../deploy/README.md). Use `INDEXLEAF_LEMONSQUEEZY_TEST_MODE=1` only on a separate sandbox. Verify the actual billed amount and period for each tier.
   - **Server-created checkout required before enabling:** **Razorpay** (`razorpay`, ₹19 / ₹79 / ₹149 per 30 days INR) and **Paddle** (`paddle`). Static redirect links stay disabled because they do not guarantee `account_ref` round-trip into webhook `notes`/`custom_data`. For Paddle, also ensure NTP clock sync (`INDEXLEAF_PADDLE_WEBHOOK_TOLERANCE`, default `5` seconds).
   - Set `INDEXLEAF_BILLING_WEBHOOK_SECRET` and `INDEXLEAF_BILLING_PORTAL_URL`. Only the existing Lemon Squeezy integration accepts per-tier HTTPS checkout links. First purchases require a valid server-created `account_ref`. Reconcile unmatched payments against provider records before granting access.
   - Test confirmed, pending, canceled, expired, failed, mismatched checkout email, duplicate, delayed, paused, and renewal events in sandbox before charging real users.
5. **Legal & trust final pass:**
   - Set `INDEXLEAF_CONTACT_EMAIL` to your real support inbox.
   - Review and replace the draft wording in `backend/templates/legal.html` (`/terms/` and `/privacy/`), including refund, external subscription cancellation, and tax policy.
   - After end-to-end testing, set `INDEXLEAF_PUBLIC_SIGNUP=1` and remove `INDEXLEAF_SIGNUP_CODE` together for public registration. With neither value, the service starts with signup closed and existing accounts can log in. A configured code always requires an invitation.
6. **Monitoring & backups:**
   - Add an uptime ping on `https://<your-domain>/healthz/` (must return `{"ready": true}`).
   - Schedule `python run.py retry_pdf_deletions` against the same database and storage as the web process. Check its exit code and investigate recurring failures. Test an account ZIP restore before inviting real users.
   - Test restoring a PostgreSQL backup into a new database. Check for duplicate subscription ownership before migration 0010, then run `python run.py migrate`. Verify that the restored PDFs still open.
   - Before scaling beyond 1 worker, move rate-limiting cache to Redis.

## 3. Windows local smoke check
```powershell
git fetch origin
git checkout main
git pull --ff-only origin main
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run.py check
python run.py migrate
python run.py test
python run.py
```
Open `http://127.0.0.1:8660/welcome/`, `/pricing/`, `/privacy/`, `/terms/`, `/account/`, and the **Reviews** tab in the main app.
