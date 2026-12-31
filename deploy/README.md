# Indexleaf test deployment

These files are optional. To keep running locally, use `Start-Indexleaf.bat` or `python run.py`. No hosting account, invitation code or new Python packages are needed for the local app.

## What changes in the hosted preview

The preview runs one Django service behind an HTTPS proxy. PostgreSQL holds accounts, sessions, library records, projects and private PDF bytes. Loading a library reads paper metadata and extracted text. Opening a PDF fetches its bytes separately after checking the signed-in account.

Use a fresh test database and practice documents. There is no automatic upload or migration from a local library. Set up independent backups before storing real work. This build has no billing yet; email verification and password reset are built in (configure SMTP below for real delivery). The invitation code limits new registrations. The local sign-in attempt counter is per process. Treat this as a private pilot until shared caching, backups, and billing are configured.

## Configuration

| Setting | Purpose |
| --- | --- |
| `DJANGO_SETTINGS_MODULE` | Set to `backend.hosted` for every management command and worker in the preview. |
| `DATABASE_URL` | A private PostgreSQL connection URL. Use the internal address for services in the same region. |
| `INDEXLEAF_SECRET_KEY` | A stable, unique random value of at least 50 characters. Leave it in the host's secret store. |
| `INDEXLEAF_SIGNUP_CODE` | A private invitation of at least 12 characters. A configured code takes precedence over public signup. |
| `INDEXLEAF_PUBLIC_SIGNUP` | With the invitation removed, set to `1` to open registration. Leave both unset to allow existing logins only. |
| `INDEXLEAF_HOST` | Exact hostname, without a scheme, path, port or wildcard. Defaults to `RENDER_EXTERNAL_HOSTNAME` on Render. |
| `PORT` | HTTP port assigned by the platform. |
| `EMAIL_HOST` | Optional SMTP host (Resend, Brevo, Postmark, SES). Omit to log email links to the server console. |
| `EMAIL_PORT` / `EMAIL_USE_TLS` | Optional SMTP port (default `587`) and TLS flag (default `true`). |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | Optional SMTP credentials kept in the host's secret store. |
| `DEFAULT_FROM_EMAIL` | Optional sender address (e.g. `Indexleaf <noreply@yourdomain.com>`). |
| `INDEXLEAF_REQUIRE_EMAIL_VERIFICATION` | Set to `1` once SMTP is configured to require email confirmation before sign-in. |
| `S3_BUCKET` | Optional private S3/Cloudflare R2 bucket for PDFs (install `boto3` when enabled). Omit to keep PDFs in PostgreSQL `StoredDocument`. |
| `S3_ENDPOINT_URL` / `S3_REGION` | Optional S3 endpoint URL (required for Cloudflare R2) and region (default `auto`). |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | Optional private object-storage credentials kept in the host's secret store. |
| `S3_PREFIX` | Optional object key prefix (default `documents`). |
| `INDEXLEAF_BILLING_PROVIDER` | Optional billing provider adapter (`preview`, `razorpay`, `lemonsqueezy`, or `paddle`). Defaults to `preview`. |
| `INDEXLEAF_BILLING_WEBHOOK_SECRET` | Optional HMAC-SHA256 secret for `POST /api/billing/webhook/` (verifies `X-Razorpay-Signature`, `X-Signature`, `Paddle-Signature`, or `X-Indexleaf-Signature`). Unset returns `503`. |
| `INDEXLEAF_PADDLE_WEBHOOK_TOLERANCE` | Optional Paddle `ts` freshness window in seconds (default `5`, matching official Paddle SDKs). |
| `INDEXLEAF_CHECKOUT_URL_STARTER` / `_PRO` / `_RESEARCHER` | Optional `https://` hosted checkout links per paid tier (legacy `INDEXLEAF_CHECKOUT_URL` applies to `pro` only). Only `lemonsqueezy` hosted links are enabled here because they document `checkout[custom][account_ref]` round-trip into `meta.custom_data`. Razorpay and Paddle static links stay disabled until server-created checkout APIs are added. |
| `INDEXLEAF_BILLING_PORTAL_URL` | Optional `https://` self-serve subscription management URL shown to active subscribers on `/account/` and inside the account-deletion warning. |
| `INDEXLEAF_CONTACT_EMAIL` | Optional project contact email shown on legal pages and sent to NCBI/Crossref during online search. |

The host must terminate HTTPS and replace the forwarded protocol header. Keep the worker behind that proxy. Do not expose a gunicorn worker directly. Never put real secrets in this repository.

## Storage and subscription checks

Run `python run.py migrate` before starting the updated service. Migration 0006 creates a queue of pending PDF deletions and records the latest subscription event time. Migration 0007 creates `CheckoutSession` records that bind checkout attempts to the authenticated account via `account_ref`. Migration 0008 adds checkout expiry, event ordering, a partial unique constraint allowing at most one pending checkout per user, and `UnmatchedBillingEvent` reconciliation records.

For external file storage, schedule `python run.py retry_pdf_deletions` with the web service settings. A failed deletion keeps the opaque file key for retry and returns a pending notice. The command exits with an error while any retries fail. Database-backed PDFs are deleted in the same transaction as their references.

Before opening checkout, test activation, pausing, cancellation, expiry, email mismatch, missing/unknown references, and delayed events in the chosen provider's sandbox. First purchases require a valid server-created `account_ref` matching account, provider, and plan; email-only webhooks never grant a new subscription. An HTTPS checkout URL, configured provider, and webhook secret are required for the open banner. The app checks recorded period end dates on access. Investigate missing renewal events and `UnmatchedBillingEvent` rows before the current period ends.

## Online search in a preview

Configure `INDEXLEAF_CONTACT_EMAIL` with a project contact for NCBI and Crossref. Set `NCBI_API_KEY` or `OPENALEX_API_KEY` in the host's secret store only if needed. These settings stay on the server. Search needs outbound HTTPS to `eutils.ncbi.nlm.nih.gov`, `api.crossref.org` and `api.openalex.org`. Use public search terms when testing. See the [search guide](../README.md#find-a-paper-online).

The preview runs a single worker. Its request pacing and account search limits are held in memory. Coordinate these limits across processes before adding workers or replicas. Avoid recording outbound query strings and authorization headers in diagnostics.

## Optional Render configuration

The [Blueprint](render.yaml) describes a free preview service and a separate free database in Singapore. It turns off automatic service deployments and disables external database connections. The free database has a limited lifetime and no managed backups. Check [Render's free plan constraints](https://render.com/docs/free) before use.

For a later deployment, first check that the chosen workspace has capacity and no conflicting resource names. Point the Blueprint at the branch containing these files and specify `deploy/render.yaml` as its path. Review the proposed resources, the generated app secret, the signup code and any potential cost before applying. No infrastructure is created just by running the local app.

To validate in a future authenticated Render environment, run `render blueprints validate deploy/render.yaml`. Local schema validation is only a structural check. The provider can still reject resource names, region availability or plan eligibility.

## What the service runs

With the environment variables set in a **separate preview environment**, use the following build and start commands.

```sh
python -m pip install -r deploy/requirements.txt
python run.py collectstatic --noinput --ignore=index.html
python run.py migrate --noinput
gunicorn backend.wsgi:application --bind "0.0.0.0:$PORT" --workers 1 --threads 3 --timeout 120 --no-control-socket
```

The HTML shell stays dynamic so the account and CSRF form come from Django. The server checks its database at `/healthz/`. A healthy response contains `{"ready": true}`.

## Acceptance checks

1. Confirm HTTPS, a healthy readiness endpoint and the invitation field on registration. Try an invalid invitation first.
2. Register a test reader. Save a fictional PDF, add notes and create a project.
3. Log into that same server in a second browser profile. Open the PDF, edit a note, then return to the first profile. Check the update notice. A save based on an older version should be rejected.
4. Restart the web worker without reusing its file directory. Reopen the PDF and confirm the note and project remain.
5. Verify a guest and a second account cannot retrieve the first reader's PDF. Check the comparison report is available only to Pro and Researcher.
6. Run `python run.py check --deploy`. The preview sets HSTS for one hour on its own hostname. Subdomain coverage and preload are deliberately off. Revisit them when operating a permanent domain.

Run the ordinary automated test suite with `backend.settings` on SQLite or a disposable PostgreSQL database. The test suite uses isolated databases and checks the preview storage through test-specific settings. The PostgreSQL test role needs permission to create a test database. Do not use a live database for tests.
