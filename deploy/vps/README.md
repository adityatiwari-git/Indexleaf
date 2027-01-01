# Run Indexleaf on one Ubuntu VPS

Use a **fresh, dedicated Ubuntu 24.04 LTS VPS** on Hostinger or GoDaddy. These commands install packages, create a local database, enable system services and configure the server's only website. A shared website plan cannot run these scripts. Keep your private key and real configuration files outside Git.

## 1. Connect your domain

1. Use the provider's VPS panel to find the public IPv4 address. Create an SSH key or select an existing one, and keep the provider's recovery console available.
2. In the DNS zone that actually hosts your nameservers, create an **A** record. For `app.example.in`, enter `app` as the name and the VPS IPv4 address as the value. For the root domain, use `@`. Remove conflicting records for this name only. Keep any existing mail records. Leave AAAA unset unless IPv6 also reaches this same server.
3. This configuration serves one exact hostname. Use DNS-only mode without an extra CDN, forwarding website or TLS proxy. Pointing another name at the server does not create a redirect or certificate for that name.
4. In the provider firewall, allow inbound TCP 80 and 443 from the internet, and the configured SSH port from your administrative IP. Keep 5432 and 8000 private. Apply equivalent IPv6 rules if enabled. Check that any firewall inside the operating system also permits these connections. Verify a second SSH login before closing your first session.

## 2. Install on the VPS

Use PowerShell or Terminal to connect with the login and SSH port given in your VPS panel. For example, `ssh root@YOUR_VPS_IP` uses port 22. Compare the SSH host key fingerprint with the provider console. Run the following **on the server**. Root users may omit `sudo`. Keep Ubuntu's default PostgreSQL cluster, port 5432 and local peer authentication.

```bash
sudo apt-get update
sudo apt-get install -y git ca-certificates
sudo install -d -m 0755 /opt/indexleaf
sudo git clone https://github.com/adityatiwari-git/Indexleaf.git /opt/indexleaf/app
cd /opt/indexleaf/app
```

Use the commit that passed CI and contains this guide. Paste the full 40-character commit ID when prompted. Replace the example hostname with your DNS name in lowercase. Verify that DNS returns your VPS address before continuing.

```bash
read -r -p "Reviewed commit ID > " revision
sudo git checkout --detach "$revision"
sudo git rev-parse HEAD
read -r -p "Public hostname > " site
getent ahostsv4 "$site"
```

If checkout failed or the printed commit or DNS address is wrong, correct it before proceeding. Run the installer only once.

```bash
sudo bash deploy/vps/install.sh "$site"
curl -fsS "https://$site/healthz/"
sudo systemctl list-timers 'indexleaf-*'
```

Expect HTTP 200 and `{"ready": true}`. Caddy requests HTTPS certificates automatically. Allow a few minutes for issuance. If needed, inspect the logs in section 6. If a package is unavailable, check that Ubuntu's Universe repository is enabled. A failed initial release after the environment file was generated can be retried with `sudo bash deploy/vps/release.sh` after fixing the cause. Leave existing database roles and secrets intact.

## 3. Set up a private pilot

The installer generates a stable Django secret and restricts `/etc/indexleaf/indexleaf.env` to root. Save an encrypted copy in a password manager separate from the VPS. Reuse this key on recovery. The app runs as the unprivileged `indexleaf` user. PostgreSQL authenticates that same local user over its Unix socket. The role has no server administration privileges.

1. Run `sudoedit /etc/indexleaf/indexleaf.env`. Use one assignment per line without `export`. Keep `INDEXLEAF_HOST` unquoted. Use single quotes around other values containing spaces. No shell commands are evaluated.
2. Enter your operator details and real support address. Configure the SMTP hostname, username, password and a verified `DEFAULT_FROM_EMAIL` on your domain. Use STARTTLS on port 587. Confirm outbound SMTP access with the host. Set `INDEXLEAF_REQUIRE_EMAIL_VERIFICATION=1` after preparing SMTP.
3. Keep `INDEXLEAF_PUBLIC_SIGNUP=0` and billing in `preview`. Set a private `INDEXLEAF_SIGNUP_CODE` of at least 12 characters for invited testers. Save the file and run the checks below. Visit `https://YOUR_HOST/welcome/` and `/register/`. Test receipt of verification and password reset messages with a real test inbox. Verify both links land on your own HTTPS site.
4. Import fictional PDFs into one test account. Add notes, create a review and export a full account ZIP. Restore it in a different empty test account. Confirm that an unrelated account cannot open the first reader's documents. Complete section 4 before accepting real research.

```bash
sudo indexleaf-manage check --deploy
sudo systemctl restart indexleaf
sudo systemctl start indexleaf-cleanup
sudo systemctl status indexleaf --no-pager
```

Django may flag HSTS subdomains and preloading. Leave these domain-wide options off until every relevant subdomain can support permanent HTTPS. This setup trusts the client IP from the **direct** Caddy connection on loopback. Keep Gunicorn bound to 127.0.0.1. One worker with four threads keeps the current in-memory throttles in one process.

## 4. Protect the data before inviting researchers

Database-backed PDFs, notes, account records and reviews are included in PostgreSQL dumps. Each release makes a pre-migration dump. A timer runs at **02:15 UTC daily** (07:45 IST). Local dumps under `/var/backups/indexleaf` are private but unencrypted. A successful backup removes local dumps older than seven days. This can lose up to one day of changes. Monitor disk usage, the age of the newest successful offsite copy and failed jobs externally. Object storage for PDFs requires separate versioning, backup and recovery tests.

### Encrypted offsite copy

A local dump is lost with the server. **Configure and verify an offsite copy before launch.** Use an empty private S3-compatible bucket or prefix in a separate account, with credentials restricted to that repository. Secure an independently protected copy or version history against deletion. Budget for retained versions. Keep the restic password outside both the server and the bucket. Without it, the archive is unrecoverable.

Run `sudoedit /etc/indexleaf/offsite.env` and enter the following with your actual values. These are separate from the app's optional PDF storage credentials.

```ini
RESTIC_REPOSITORY=s3:https://YOUR_S3_ENDPOINT/YOUR_BUCKET/indexleaf
AWS_ACCESS_KEY_ID=YOUR_BACKUP_KEY
AWS_SECRET_ACCESS_KEY=YOUR_BACKUP_SECRET
RESTIC_PASSWORD=YOUR_UNIQUE_BACKUP_PASSWORD
```

Initialize a **new, empty** repository once. For an existing repository skip `init`.

```bash
sudo chmod 0600 /etc/indexleaf/offsite.env
sudo indexleaf-restic init
sudo systemctl start indexleaf-backup
sudo journalctl -u indexleaf-offsite -n 20 --no-pager
sudo indexleaf-restic snapshots --tag indexleaf
sudo indexleaf-restic check
```

After each successful local dump, the offsite service runs automatically if this file is present. It may still be uploading when the backup command returns. Verify a new snapshot appears. Restic retains remote snapshots until you explicitly expire them. Set and disclose a retention period. For example, preview `sudo indexleaf-restic forget --tag indexleaf --keep-daily 7 --dry-run`. Only after review, apply the chosen retention and pruning policy. Each snapshot contains the current rolling local set, so files in snapshots can outlive local copies. Account for bucket version history as well.

### Recovery drill

Test before launch and repeat periodically. Use a **new empty directory** and **new database name** each time. Budget enough free space for the restored dumps and the test database. Review the selected filename before restoring. Never run a dump from an untrusted source.

```bash
drill=$(sudo -u postgres mktemp -d /var/lib/postgresql/restore-XXXXXXXX)
sudo indexleaf-restic restore latest --tag indexleaf --target "$drill"
dump=$(sudo -u postgres find "$drill/var/backups/indexleaf" -name 'indexleaf-*.dump' -type f | sort | tail -1)
echo "$dump"
db="indexleaf_drill_$(date -u +%Y%m%d%H%M%S)"
sudo -u postgres createdb --owner=indexleaf "$db" &&
sudo -u postgres pg_restore --role=indexleaf --no-owner --no-privileges --exit-on-error --single-transaction -d "$db" "$dump" &&
sudo -u indexleaf psql -X -d "$db" -c 'SELECT (SELECT count(*) FROM backend_paper) AS papers, (SELECT count(*) FROM backend_review) AS reviews, (SELECT count(*) FROM backend_storeddocument) AS pdfs'
```

Compare counts to the expected snapshot. In an isolated recovery environment, open a known sample PDF and review. Remove only the disposable database and private drill files after checking the names. For a real incident, stop writes and preserve the current database. Restore into a new database, match the code version, and reconcile payment activity since the backup before reopening. On a replacement machine keep billing and registrations closed during the drill. If changing the active database name, update the backup target in `backup.sh` and verify a new offsite restore before reopening.

## 5. Enable checkout and register readers

Follow [the separate launch checklist](../../docs/LAUNCH_CHECKLIST.md) to test a private Razorpay sandbox, configure policies, and open paid or free registration. Do not reuse the test database for production.

## 6. Monitor and update

```bash
sudo systemctl --failed
sudo systemctl list-timers 'indexleaf-*'
sudo journalctl -u indexleaf -u caddy -u indexleaf-cleanup -u indexleaf-backup -u indexleaf-offsite -n 60 --no-pager
df -h
```

Keep logs private. Monitor the public `/healthz/` endpoint independently. Check the backup timestamp and verify offsite snapshots even if the service is healthy.

Run reviewed updates during a maintenance window. Save the old commit ID, verify the new one and check the new revision's migration notes before running the release script.

```bash
cd /opt/indexleaf/app
sudo git status --short
sudo git rev-parse HEAD
sudo git fetch origin
read -r -p "New tested commit ID > " revision
sudo git checkout --detach "$revision" && sudo bash deploy/vps/release.sh
```

If the checkout or migration fails, keep writes closed. Restore the previous reviewed commit using the same commands only when compatible with the current schema. Otherwise restore the pre-migration dump into a fresh database, verify it and reconcile any new subscriptions before switching traffic back. Recheck HTTPS, login, checkout status, cleanup and timers after any release.
