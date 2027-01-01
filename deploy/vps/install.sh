#!/bin/bash
# Bootstrap a fresh, dedicated Ubuntu 24.04 server once.
set -euo pipefail
cd /opt/indexleaf/app
vps=deploy/vps
host=${1:-}
die() { echo "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || die 'Run with sudo.'
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || die 'Use a dedicated Ubuntu 24.04 VPS.'
[[ ${#host} -le 253 && $host =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]] ||
  die 'Pass one lowercase hostname, for example app.example.in'
[[ ! -e /etc/indexleaf/indexleaf.env ]] || die 'Already configured. Use release.sh for updates.'
[[ ! -e /etc/caddy/Caddyfile ]] || die 'A Caddy site already exists. Use a fresh VPS.'
if id indexleaf &>/dev/null; then die 'The indexleaf user already exists. Inspect the server first.'; fi

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  ca-certificates curl caddy postgresql-16 postgresql-client-16 python3.12-venv restic

# Ubuntu's default main cluster uses peer authentication for local Unix sockets.
systemctl enable --now postgresql.service
systemctl start postgresql@16-main.service
listen=$(runuser -u postgres -- psql -XAt -d postgres -c 'SHOW listen_addresses')
case "$listen" in
  ''|localhost|127.0.0.1|::1) ;;
  *) die 'PostgreSQL must listen locally only. Inspect its configuration.' ;;
esac
runuser -u postgres -- createuser --no-superuser --no-createdb --no-createrole indexleaf
runuser -u postgres -- createdb --owner=indexleaf indexleaf
useradd --system --user-group --home-dir /var/lib/indexleaf --shell /usr/sbin/nologin indexleaf
install -d -o indexleaf -g indexleaf -m 0700 /var/lib/indexleaf
install -d -o postgres -g postgres -m 0700 /var/backups/indexleaf
install -d -m 0700 /etc/indexleaf
runuser -u indexleaf -- psql -X -w -d indexleaf -c 'SELECT current_user, current_database()'

# Never put the Django key on a command line or print it.
python3.12 - "$host" <<'PY'
import os, secrets, sys
from pathlib import Path

template = Path("deploy/vps/indexleaf.env.example").read_text()
template = template.replace("INDEXLEAF_HOST=\n", f"INDEXLEAF_HOST={sys.argv[1]}\n")
template = template.replace("INDEXLEAF_SECRET_KEY=\n", f"INDEXLEAF_SECRET_KEY={secrets.token_urlsafe(64)}\n")
os.umask(0o077)
with Path("/etc/indexleaf/indexleaf.env").open("x") as out:
    out.write(template)
PY

# Save the distribution default before the first managed Caddy configuration.
cp -p /etc/caddy/Caddyfile /etc/caddy/Caddyfile.distribution
python3.12 -m venv /opt/indexleaf/venv
exec /bin/bash "$vps/release.sh"
