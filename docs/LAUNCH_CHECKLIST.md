# Indexleaf Public SaaS Launch Checklist

This checklist covers everything you (the solo founder) need to turn the verified codebase into a live public paid SaaS.

## 1. Already built & verified in CI
- Core Library, PDF.js reader/text extraction, collections, search/filter/sort, duplicates, side-by-side compare, CSV/RIS/BibTeX/JSON exports.
- Systematic **Reviews workspace** (Overview/PICO/criteria history, search log & provenance-preserving dedup, two-stage screening with full-state Undo, evidence table & study linking, derived PRISMA 2020 SVG/text/CSV/JSON backups/Pro HTML report).
- Accounts with CSRF protection, isolated per-user libraries, email verification (`/verify-email/` + subtle in-app reminder), and password reset (`/password-reset/`).
- Public landing (`/welcome/`), pricing (`/pricing/`), draft legal pages (`/terms/`, `/privacy/`), and signed-in `/account/` (linked directly from the top-bar email) with full account ZIP export and atomic restore (`/account/export/`, `/account/restore/`), billing status (`/account/billing/status/`), and password-confirmed deletion with external subscription warning & `PendingDocumentDeletion` retries (`0006_reliable_storage_and_billing.py`).
- Optional **PostgreSQL 16**, **private S3 / Cloudflare R2 PDF storage** (`S3DocumentStorage`), and **SMTP email** configuration via `backend/hosted.py`.
- Provider-agnostic `Subscription` + `BillingEvent` + `CheckoutSession` (`0007_checkout_sessions.py`) models, server-bound `POST /account/billing/checkout/`, and signed webhook adapters for **Razorpay**, **Lemon Squeezy**, and **Paddle** (`POST /api/billing/webhook/`, including Paddle's 5-second default timestamp freshness validation).

## 2. One-time setup when you are ready to launch
1. **Pick hosting + managed PostgreSQL:**
   - Recommended starter: **Render** (using `deploy/render.yaml`) or **Railway** with a managed PostgreSQL 16 database and **daily automated backups** turned on.
   - Set `DJANGO_SETTINGS_MODULE=backend.hosted`, `DATABASE_URL`, `INDEXLEAF_SECRET_KEY` (50+ random chars), `INDEXLEAF_HOST`, and (initially) `INDEXLEAF_SIGNUP_CODE`.
2. **Set up private PDF object storage (Cloudflare R2 or AWS S3):**
   - Create a **private** bucket (no public access).
   - Add `boto3` to `deploy/requirements.txt`, then set `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION=auto`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`.
3. **Set up transactional email (Resend, Brevo, or Postmark):**
   - Verify your custom domain (SPF/DKIM/DMARC).
   - Set `EMAIL_HOST`, `EMAIL_PORT=587`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`, and `INDEXLEAF_REQUIRE_EMAIL_VERIFICATION=1`.
4. **Pick one payment provider & configure webhooks:**
   - **India-first (₹39/mo INR):** Razorpay Subscriptions (`INDEXLEAF_BILLING_PROVIDER=razorpay`). Point webhook to `https://<your-domain>/api/billing/webhook/` and ensure `account_ref` is forwarded in subscription `notes` (keep `user_email` as a secondary display field only).
   - **Global from day one (US$3/mo USD, handles VAT/GST automatically):** Paddle (`paddle`) or Lemon Squeezy (`lemonsqueezy`). Forward `account_ref` in `custom_data`. For Paddle, verify server clock sync (NTP) because timestamp tolerance defaults to `5` seconds (`INDEXLEAF_PADDLE_WEBHOOK_TOLERANCE`).
   - Set `INDEXLEAF_BILLING_WEBHOOK_SECRET`, `INDEXLEAF_CHECKOUT_URL` (`https://...`), and `INDEXLEAF_BILLING_PORTAL_URL` (`https://...`). Confirm your hosted checkout forwards the `account_ref` query parameter from `POST /account/billing/checkout/` into webhook metadata before enabling live charges.
   - Test confirmed, pending, failed, mismatched checkout email, duplicate, delayed, paused, canceled, and expired events in sandbox first.
5. **Legal & trust final pass:**
   - Set `INDEXLEAF_CONTACT_EMAIL` to your real support inbox.
   - Review and replace the draft wording in `backend/templates/legal.html` (`/terms/` and `/privacy/`), including refund, external subscription cancellation, and tax policy.
   - After end-to-end testing, set `INDEXLEAF_PUBLIC_SIGNUP=1` and remove `INDEXLEAF_SIGNUP_CODE` together for public registration. With neither value, the service starts with signup closed and existing accounts can log in. A configured code always requires an invitation.
6. **Monitoring & backups:**
   - Add an uptime ping on `https://<your-domain>/healthz/` (must return `{"ready": true}`).
   - Schedule `python run.py retry_pdf_deletions` against the same database and storage as the web process. Check its exit code and investigate recurring failures. Test an account ZIP restore before inviting real users.
   - Test restoring a PostgreSQL backup into a fresh database before inviting paying customers.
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
