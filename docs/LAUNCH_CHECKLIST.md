# Indexleaf Public SaaS Launch Checklist

This checklist covers everything you (the solo founder) need to turn the verified codebase into a live public paid SaaS.

## 1. Already built & verified in CI
- Core Library, PDF.js reader/text extraction, collections, search/filter/sort, duplicates, side-by-side compare, CSV/RIS/BibTeX/JSON exports.
- Systematic **Reviews workspace** (Overview/PICO/criteria history, search log & provenance-preserving dedup, two-stage screening with full-state Undo, evidence table & study linking, derived PRISMA 2020 SVG/text/CSV/JSON backups/Pro HTML report).
- Accounts with CSRF protection, isolated per-user libraries, email verification (`/verify-email/`), and password reset (`/password-reset/`).
- Public landing (`/welcome/`), pricing (`/pricing/`), draft legal pages (`/terms/`, `/privacy/`), and signed-in `/account/` with one-click full ZIP export and password-confirmed deletion.
- Optional **PostgreSQL 16**, **private S3 / Cloudflare R2 PDF storage** (`S3DocumentStorage`), and **SMTP email** configuration via `backend/hosted.py`.
- Provider-agnostic `Subscription` + `BillingEvent` models and signed webhook adapters for **Razorpay**, **Lemon Squeezy**, and **Paddle** (`POST /api/billing/webhook/`).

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
   - **India-first (₹39/mo INR):** Razorpay Subscriptions (`INDEXLEAF_BILLING_PROVIDER=razorpay`). Point webhook to `https://<your-domain>/api/billing/webhook/` and pass `user_email` in subscription `notes`.
   - **Global from day one (US$3/mo USD, handles VAT/GST automatically):** Paddle (`paddle`) or Lemon Squeezy (`lemonsqueezy`). Pass `user_email` in `custom_data`.
   - Set `INDEXLEAF_BILLING_WEBHOOK_SECRET`, `INDEXLEAF_CHECKOUT_URL` (`https://...`), and `INDEXLEAF_BILLING_PORTAL_URL` (`https://...`).
5. **Legal & trust final pass:**
   - Set `INDEXLEAF_CONTACT_EMAIL` to your real support inbox.
   - Review and replace the draft wording in `backend/templates/legal.html` (`/terms/` and `/privacy/`), including refund and tax policy.
   - Remove the private signup gate (`INDEXLEAF_SIGNUP_CODE`) only after testing registration, verification, reset, checkout, cancel, export, and account deletion end-to-end.
6. **Monitoring & backups:**
   - Add an uptime ping on `https://<your-domain>/healthz/` (must return `{"ready": true}`).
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
