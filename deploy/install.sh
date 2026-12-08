#!/usr/bin/env bash
# Install / update the financial dashboard on Ubuntu 24.04. Run as root from the project directory:
#   sudo bash deploy/install.sh fin.praevisio.be
# Separate from AmbuMetric: own user (fin), folders (/opt/fin, /var/lib/fin, /etc/fin), port 8810 and nginx site.
set -euo pipefail
DOMEIN="${1:?gebruik: install.sh <domein>}"
APP=/opt/fin
DATA=/var/lib/fin
ETC=/etc/fin
SRC="$(cd "$(dirname "$0")/.." && pwd)"

# Only what is missing: never upgrade (and so restart) an nginx that other sites on this server use.
MISSING=""
for p in python3-venv python3-pip nginx certbot python3-certbot-nginx rsync sqlite3; do
  dpkg -s "$p" >/dev/null 2>&1 || MISSING="$MISSING $p"
done
if [ -n "$MISSING" ]; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-upgrade $MISSING >/dev/null
fi

id fin >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin fin
install -d -o fin -g fin -m 750 "$DATA"
install -d -o root -g fin -m 750 "$ETC"

rsync -a --delete --exclude .env --exclude data --exclude secrets --exclude previews --exclude .venv --exclude __pycache__ "$SRC/" "$APP/"
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

if [ ! -f "$ETC/fin.env" ]; then
  cat > "$ETC/fin.env" <<EOT
FIN_SESSION_SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
FIN_COOKIE_SECURE=1
FIN_DATA_DIR=$DATA
FIN_SECRETS=$ETC/invantive.json
EOT
fi
[ -f "$ETC/invantive.json" ] || echo '{}' > "$ETC/invantive.json"
chown root:fin "$ETC/fin.env" "$ETC/invantive.json"
chmod 640 "$ETC/fin.env" "$ETC/invantive.json"

cat > /usr/local/bin/fin <<'EOT'
#!/usr/bin/env bash
# Management commands as the service user, e.g.: fin add-user x@y.be --klant praevisio
set -a; . /etc/fin/fin.env; set +a
cd /opt/fin
exec sudo -E -u fin /opt/fin/.venv/bin/python -m fin.cli "$@"
EOT
chmod 750 /usr/local/bin/fin

cp "$APP"/deploy/fin-*.service "$APP"/deploy/fin-*.timer /etc/systemd/system/
# Only on first install: certbot adds the HTTPS settings to this file afterwards, never overwrite them.
if [ ! -f /etc/nginx/sites-available/fin ]; then
  sed "s/DOMEIN/$DOMEIN/g" "$APP/deploy/nginx-fin.conf" > /etc/nginx/sites-available/fin
fi
ln -sf /etc/nginx/sites-available/fin /etc/nginx/sites-enabled/fin
nginx -t
systemctl daemon-reload
systemctl enable --now fin-web fin-backup.timer
# Sync on the server only when it holds Invantive logins. Without them (US server: Invantive blocks it) the PC syncs
# and pushes the data: tools/pc_sync.py.
if python3 -c "import json,sys; sys.exit(0 if json.load(open('$ETC/invantive.json')) else 1)"; then
  systemctl enable --now fin-sync.timer
else
  systemctl disable --now fin-sync.timer 2>/dev/null || true
fi
systemctl restart fin-web
systemctl reload nginx
ufw allow 'Nginx Full' >/dev/null

echo
echo "Klaar. Volgende stappen:"
echo "  1. HTTPS:      certbot --nginx -d $DOMEIN"
echo "  2. Klant:      fin add-klant <slug> \"<naam>\""
echo "  3. Invantive:  login per klant in $ETC/invantive.json, daarna: fin sync <slug> (en install.sh opnieuw voor de timer)"
echo "                of vanaf de pc: python tools/pc_sync.py --force (als Invantive deze server blokkeert)"
echo "  4. Gebruiker:  fin add-user <email> --klant <slug>   (admin: --rol admin)"
