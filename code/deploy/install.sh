#!/usr/bin/env bash
# Installs or updates AlgoTrade on an Ubuntu 24.04 server.
#   sudo bash code/deploy/install.sh your-name.duckdns.org
# Safe to run again: saved logins, keys and data are left alone.
set -euo pipefail

DOMAIN="${1:-}"
if [[ ! "$DOMAIN" =~ ^[a-z0-9-]+(\.[a-z0-9-]+)+$ ]]; then
    echo "Give the web name in small letters, for example: sudo bash $0 your-name.duckdns.org"
    exit 1
fi
if [[ $EUID -ne 0 ]]; then
    echo "Start it with sudo."
    exit 1
fi
CODE="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/algotrade
STORE=/var/lib/algotrade

echo "== Security updates and needed programs"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get upgrade -y -q --with-new-pkgs        # also kernel packages, which a plain upgrade holds back
apt-get install -y -q python3-venv caddy
timedatectl set-timezone Asia/Kolkata

echo "== Folders and a user that cannot log in"
id algotrade >/dev/null 2>&1 || useradd --system --home "$STORE" --shell /usr/sbin/nologin algotrade
install -d -o root -g root -m 755 "$APP" /etc/algotrade
install -d -o algotrade -g algotrade -m 700 "$STORE" "$STORE/data" "$STORE/keys" "$STORE/backups"

echo "== The website code"
rm -rf "$APP/code"
cp -r "$CODE" "$APP/code"
python3 -m venv "$APP/venv"
# only the exact, fingerprinted packages of requirements.txt, and only ready-made files (no code runs while installing)
"$APP/venv/bin/pip" install -q --require-hashes --only-binary=:all: -r "$APP/code/requirements.txt"
chmod -R a+rX,go-w "$APP"

cat > /etc/algotrade/settings <<SETTINGS
ALGOTRADE_DOMAIN=$DOMAIN
ALGOTRADE_DATA=$STORE/data
ALGOTRADE_KEY_FILE=$STORE/keys/vault.key
ALGOTRADE_BACKUPS=$STORE/backups
PYTHONUNBUFFERED=1
PYTHONDONTWRITEBYTECODE=1
SETTINGS

# the command for making logins on the server
cat > /usr/local/bin/algotrade-users <<'USERS'
#!/usr/bin/env bash
set -a; . /etc/algotrade/settings; set +a
cd /opt/algotrade/code
exec sudo -E -u algotrade /opt/algotrade/venv/bin/python manage_users.py "$@"
USERS
chmod 755 /usr/local/bin/algotrade-users

# the command that says what the website may do: Read only, Practice or Live (only you can run it)
cat > /usr/local/bin/algotrade-mode <<'MODE'
#!/usr/bin/env bash
set -a; . /etc/algotrade/settings; set +a
cd /opt/algotrade/code
exec sudo -E -u algotrade /opt/algotrade/venv/bin/python manage_mode.py "$@"
MODE
chmod 755 /usr/local/bin/algotrade-mode

# the command that prints the saved history as a CSV file (only you can run it)
cat > /usr/local/bin/algotrade-history <<'HISTORY'
#!/usr/bin/env bash
set -a; . /etc/algotrade/settings; set +a
cd /opt/algotrade/code
exec sudo -E -u algotrade /opt/algotrade/venv/bin/python manage_history.py "$@"
HISTORY
chmod 755 /usr/local/bin/algotrade-history

echo "== Start by itself, and again if it stops"
install -m 644 "$APP/code/deploy/algotrade.service" /etc/systemd/system/algotrade.service
systemctl daemon-reload
systemctl enable -q algotrade
systemctl restart algotrade

echo "== HTTPS"
sed "s/__DOMAIN__/$DOMAIN/" "$APP/code/deploy/Caddyfile" > /etc/caddy/Caddyfile
systemctl enable -q caddy
systemctl restart caddy

sleep 3
systemctl is-active algotrade caddy
echo
echo "Done. Now:"
echo "  1. In Lightsail, open port 443 (HTTPS) in the server's Networking firewall."
echo "  2. Make your login:   sudo algotrade-users add"
echo "  3. Open https://$DOMAIN"
echo "  The website starts in READ ONLY. See or change it with:  sudo algotrade-mode"
if [[ -f /var/run/reboot-required ]]; then
    echo "  The updates also need a restart:  sudo reboot"
fi
