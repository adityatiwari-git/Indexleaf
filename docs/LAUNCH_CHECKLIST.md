# Indexleaf launch checklist

This release supports a single-host Django installation and an optional India launch with Razorpay Subscriptions. Start closed. Use a separate database for the payment sandbox. No credentials belong in the repository.

## 1. Choose a domain and server

Use a domain you can renew, such as an available .in or .com. Check spelling, existing brands, the total for the full term, renewal and tax. Enable two-factor authentication and renewal reminders. Check whether your VPS includes your preferred domain before buying a second registration.

- [Hostinger domains](https://www.hostinger.com/in/domain-name-search) and [Hostinger VPS](https://www.hostinger.com/in/vps-hosting). KVM 2 is a reasonable starting size for a small paid pilot. KVM 1 is a lower-cost option for a few testers.
- [GoDaddy domains](https://www.godaddy.com/en-in/domains) and [GoDaddy VPS](https://www.godaddy.com/en-in/hosting/vps-hosting). The same Ubuntu installation works with a self-managed VPS. Use the plan with at least 4 GB RAM for the pilot and monitor storage.
- You can register the domain at either provider and rent the VPS at the other. Choose plain Ubuntu 24.04 LTS. Skip website-builder, WordPress and control-panel add-ons for this installation.
- In the authoritative DNS zone, point one A record at the VPS IPv4 address. Use `@` for the root domain or `app` for a subdomain. Use only the hostname you choose in Django, Caddy, email links and provider settings. [Hostinger DNS](https://www.hostinger.com/support/1583227-how-to-point-a-domain-to-your-vps-at-hostinger/) · [GoDaddy DNS](https://www.godaddy.com/en-in/help/add-an-a-record-19238)

## 2. Install the reviewed revision

Follow [the Ubuntu runbook](../deploy/vps/README.md) for complete commands, firewall rules, SSH, Caddy, PostgreSQL 16, systemd, migrations, private backups and recovery. Confirm the branch revision has passed GitHub Actions before installing it. Existing installations should take a separate backup before migration 0010 and reconcile duplicate subscriptions before migrating. Check pre-existing duplicate merges manually, as earlier versions did not store all the provenance needed for Undo.

- [ ] Signed-out visitors see the public site, while signed-in readers reach their own library. Verify `/healthz/` and the HTTPS redirect. Confirm port 8000 and PostgreSQL stay private.
- [ ] Use `sudoedit /etc/indexleaf/indexleaf.env` on the server. Set the public operator name and contact address. Add a business address if applicable. Set the SMTP server, verified sender, password and encrypted connection. Confirm SPF, DKIM and DMARC with the mail provider. Keep your support mailbox separate from no-reply delivery if needed.
- [ ] Set `INDEXLEAF_REQUIRE_EMAIL_VERIFICATION=1`. Leave public signup at 0 and set an invitation code of 12 or more characters. Test registration, verification, sign-in and password reset from a real inbox. Use fictional research for these tests.
- [ ] Read and customize `backend/templates/legal.html` for your actual business, processors, retention schedule, prices, cancellation and refund practices. Review applicable privacy, tax and consumer obligations with a qualified adviser. Set `INDEXLEAF_POLICY_APPROVED=1` only after approval. Check `/about/`, `/contact/`, `/pricing/`, `/privacy/`, `/terms/` and `/refunds/` on mobile.
- [ ] Restore a private offsite backup into a separate database. Inspect a sample PDF and notes. Verify another account cannot read them. Check remaining disk space after the drill. Keep an independent encrypted copy of the configuration.

## 3. Prepare Razorpay

[Submit the website and business details](https://razorpay.com/docs/payments/dashboard/account-settings/business-website-details) and complete account activation. Confirm Subscriptions is available on your account. Use a dedicated empty review account if the provider requests one. Never provide an admin or personal login.

Create three [subscription plans](https://razorpay.com/docs/api/payments/subscriptions/create-plan) in Test Mode. The app verifies the plan with a read-only API call before creating a subscription. Each payment covers exactly 30 days. A calendar month will fail verification. If the dashboard cannot create this interval, use the official plan API with `period=daily`, `interval=30`, and the amounts below. Do not create duplicate plans when retrying. Record their plan IDs.

| Name | Price per cycle | Currency | API amount in paise |
| --- | ---: | --- | ---: |
| Starter | ₹19 | INR | 1900 |
| Pro | ₹79 | INR | 7900 |
| Researcher | ₹149 | INR | 14900 |

Checkout uses one unit and up to 12 payments including the first. The renewal stops after the final paid cycle. Confirm these terms before enabling live billing. The USD amounts in local preview are not available through this checkout.

Add `https://YOUR_HOST/api/billing/webhook/` in Test Mode. Keep the trailing slash. Choose a unique webhook secret independent of the API secret. Subscribe to [Razorpay subscription events](https://razorpay.com/docs/webhooks/subscriptions) for authenticated, activated, charged, updated, pending, halted, paused, resumed, cancelled and completed, plus expired if offered. Monitor webhook delivery failures. A successful browser redirect alone cannot grant access.

## 4. Test privately before production

On a fresh VPS, you may rehearse on the same hostname **before opening registration**. Stop the app, create a separate database once and switch the environment to that database. Production backups target `indexleaf` only. Use fictional data in the sandbox. Use an independent server and hostname if production is already in use.

```bash
sudo systemctl stop indexleaf indexleaf-cleanup.timer indexleaf-cleanup.service
sudo -u postgres createdb --owner=indexleaf indexleaf_sandbox
sudoedit /etc/indexleaf/indexleaf.env
```

Replace the corresponding values in the existing environment file. Keep the other settings, including the invitation code, encrypted mail, verified sender and policy settings. Use only test credentials here.

```ini
DATABASE_URL=postgresql://indexleaf@/indexleaf_sandbox
INDEXLEAF_PUBLIC_SIGNUP=0
INDEXLEAF_BILLING_PROVIDER=razorpay
INDEXLEAF_RAZORPAY_MODE=test
INDEXLEAF_RAZORPAY_CHECKOUT=1
INDEXLEAF_RAZORPAY_KEY_ID=rzp_test_REPLACE
INDEXLEAF_RAZORPAY_KEY_SECRET=REPLACE
INDEXLEAF_BILLING_WEBHOOK_SECRET=DIFFERENT_TEST_WEBHOOK_SECRET
INDEXLEAF_RAZORPAY_PLAN_STARTER=plan_REPLACE1
INDEXLEAF_RAZORPAY_PLAN_PRO=plan_REPLACE2
INDEXLEAF_RAZORPAY_PLAN_RESEARCHER=plan_REPLACE3
```

```bash
sudo indexleaf-manage migrate --noinput
sudo indexleaf-manage launch_check --smtp --provider
sudo systemctl start indexleaf indexleaf-cleanup.timer
```

- [ ] Verify the Test checkout label and the right INR amount on every tier. Use provider test payments. Keep the original Indexleaf tab open. After payment visit `/account/billing/status/` and compare with the dashboard. Authentication of a mandate alone must not grant paid access.
- [ ] Test two checkout clicks, rejected payment, retry, pending cancellation, paid cancellation from Account settings, webhook redelivery, refund handling and the end of a billing period. Confirm a competing account gets no access. Account deletion must wait for billing to resolve.
- [ ] Verify a real email round trip. Import two PDFs, add notes, compare, create a PICO review, screen records, download reports, restore a ZIP to an empty account and verify the attachments.
- [ ] If a payment is under review, use the checkout reference and subscription ID to verify the transaction in the dashboard. Check amount, tier, paid-through date, ownership and any other mandate before using `sudo indexleaf-manage resolve_billing_review --help`. A release must never leave a billing mandate running. Manually reconcile refunds in the provider dashboard. The app does not issue refunds automatically.

## 5. Switch to production

1. End test mandates and disable the test webhook. Stop the app and cleanup timer as above. Restore `DATABASE_URL=postgresql://indexleaf@/indexleaf`. Keep the sandbox isolated and out of production. Use the original production Django key.
2. Create matching plans and the webhook in **Live Mode**. Replace the test key pair, all three plan IDs and the separate webhook secret. Set `INDEXLEAF_RAZORPAY_MODE=live` with `INDEXLEAF_RAZORPAY_CHECKOUT=0`. Keep the invitation code. Run `sudo indexleaf-manage migrate --noinput` then `sudo indexleaf-manage launch_check --smtp --provider`. Fix errors before restarting the app.
3. When prepared to take real payments, set `INDEXLEAF_RAZORPAY_CHECKOUT=1`. Run `sudo indexleaf-manage launch_check --paid --smtp --provider` then `sudo systemctl start indexleaf indexleaf-cleanup.timer`. With consent and following the provider’s rules, verify a legitimate first purchase, receipt, cancellation, webhook and settlement. A live checkout can charge real money.
4. After a successful pilot set `INDEXLEAF_PUBLIC_SIGNUP=1`, clear `INDEXLEAF_SIGNUP_CODE` and run `sudo indexleaf-manage launch_check --public --paid --smtp --provider`. Restart with `sudo systemctl restart indexleaf`. Recheck the site from a different device. These checks connect to SMTP and read plans. They do not send emails, make payments or prove delivery.
5. For a free-only launch leave billing in `preview` with public signup and approved policies. Use `sudo indexleaf-manage launch_check --public --smtp`. For an active paid service, pause **new** checkouts with `INDEXLEAF_RAZORPAY_CHECKOUT=0` and a restart. Keep the live provider and webhook secret configured so existing subscriptions and cancellations continue to work.

## 6. Operate the service

Check health and free disk space, backup results, mail delivery, repeated payment events and failed cleanup daily. Confirm restoration regularly. Monitor library size, memory and upload failures. The starter VPS is a single point of failure. For large PDF collections, use private object storage with independent backups. The default proxy caps a normal request at 224 MiB and an account restore at 1 GiB. Support larger recoveries separately. Move throttling to shared storage before adding more workers.

The [VPS guide](../deploy/vps/README.md) covers recovery and updates. [Other deployment options](../deploy/README.md) include an invitation-only Render configuration. Its free database is unsuitable for durable commercial data.

## 7. Search visibility and the free pilot

1. If eligible for a [GitHub Student Developer Pack](https://education.github.com/pack) offer, search your brand on the [.TECH redemption page](https://get.tech/github-student-developer-pack), select a standard domain and verify GitHub at checkout. Check the first-year total, renewal, conditions and registrant email. Leave DNS with the registrar if you prefer. Point its A record to your server as in step 1. Registration and hosting are separate.
2. Set one hostname in `INDEXLEAF_HOST`. First test the free site with checkout disabled. On a phone and laptop, open `/compare-research-papers/`, try both fictional PDFs, find “canopy”, write a note and open the CSV. Also test your own non-sensitive PDF in a signed-in account. Check that it survives sign-out and sign-in, and another account cannot read it. Work in quick comparison stays on that page. A signed-in library import is a different operation.
3. In private preview, expect an empty `/sitemap.xml` and `X-Robots-Tag: noindex` on pages. Verify this before sharing an invitation. The guest library, login, accounts, APIs and practice PDFs keep the noindex header. Access control is enforced separately.
4. Once ready for public registration, follow step 5. With approved policies and public signup outside a payment sandbox, check that `/robots.txt` points to the HTTPS sitemap, which should include only public pages. Confirm `/welcome/`, `/compare-research-papers/` and `/research-paper-analysis/` work in a signed-out browser with a canonical link to the chosen host. Test a URL containing `?utm_source=instagram` too. Its canonical link should omit the query string.
5. Use [Google Search Console](https://search.google.com/search-console) to add a domain property, publish the TXT record Google supplies at the DNS provider and click Verify. Submit the sitemap URL, then use URL Inspection on the comparison tool and the analysis guide. Leave personal libraries and account URLs out of submissions. Review impressions and clicks for comparison and analysis queries over the following weeks. Indexing and rank are not guaranteed.
6. Link to the comparison tool from your public bio only after it is online. Describe it as phrase search and reviewer-written analysis. Test any AI or paid functionality separately before advertising it. Keep research text and filenames out of tracking links.
