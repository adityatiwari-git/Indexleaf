#!/bin/bash
# Run after install.sh or a reviewed code update. Expect a short maintenance window.
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run with sudo.' >&2; exit 1; }
cd /opt/indexleaf/app
vps=deploy/vps
host=$(sed -n 's/^INDEXLEAF_HOST=//p' /etc/indexleaf/indexleaf.env)
[[ ${#host} -le 253 && $host =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]] ||
  { echo 'Set INDEXLEAF_HOST to one unquoted lowercase hostname.' >&2; exit 1; }
if ! grep -qxF '# Managed by Indexleaf on a dedicated VPS' /etc/caddy/Caddyfile &&
   ! cmp -s /etc/caddy/Caddyfile /etc/caddy/Caddyfile.distribution; then
  echo 'Refusing to replace a custom Caddy configuration.' >&2
  exit 1
fi
tmp=$(mktemp)
trap 'rm -f -- "$tmp"' EXIT
sed "s/@HOST@/$host/g" "$vps/Caddyfile" > "$tmp"
caddy validate --config "$tmp" --adapter caddyfile

install -m 0755 "$vps/indexleaf-manage" "$vps/indexleaf-restic" /usr/local/sbin/
install -m 0644 "$vps"/*.service "$vps"/*.timer /etc/systemd/system/
systemctl daemon-reload
# Stop writes and take a pre-migration dump even when applying a hotfix.
systemctl stop indexleaf-cleanup.timer indexleaf-cleanup.service indexleaf.service
systemctl start indexleaf-backup.service
/opt/indexleaf/venv/bin/python -m pip install --only-binary=:all: -r deploy/requirements.txt
install -d -o indexleaf -g indexleaf -m 0750 staticfiles
/usr/local/sbin/indexleaf-manage check --deploy
/usr/local/sbin/indexleaf-manage collectstatic --clear --noinput --ignore=index.html
/usr/local/sbin/indexleaf-manage migrate --noinput
systemctl enable --now indexleaf.service
curl --fail --silent --show-error --max-time 10 --retry 10 --retry-delay 1 --retry-connrefused \
  -H "Host: $host" -H 'X-Forwarded-Proto: https' http://127.0.0.1:8000/healthz/ |
  grep -Eq '"ready":[[:space:]]*true'
install -m 0644 "$tmp" /etc/caddy/Caddyfile
systemctl enable --now caddy.service indexleaf-cleanup.timer indexleaf-backup.timer
systemctl reload caddy.service
echo "Local app healthy. Check DNS and certificate issuance with curl -fsS https://$host/healthz/"
