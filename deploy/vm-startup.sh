#!/bin/bash
# Runs on the Compute Engine VM at every boot (set as its startup-script).
# Installs the app from instance metadata and runs it behind gunicorn on port 80,
# with the Cloud SQL Auth Proxy listening on 127.0.0.1:3307.
set -euo pipefail
exec > >(tee -a /var/log/trivia-startup.log) 2>&1
echo "=== trivia startup $(date -u +%FT%TZ) ==="

MD=http://metadata.google.internal/computeMetadata/v1/instance/attributes
get() { curl -sf -H "Metadata-Flavor: Google" "$MD/$1"; }

APP_DIR=/opt/trivia/app
VENV=/opt/trivia/venv
PROXY_VERSION=v2.28.2
SQL_INSTANCE="$(get sql-instance)"

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3-venv curl

id trivia >/dev/null 2>&1 || useradd --system --home /opt/trivia --shell /usr/sbin/nologin trivia
mkdir -p "$APP_DIR"

# App code: a base64 tarball of app.py, requirements.txt and static/.
rm -rf "$APP_DIR/static" "$APP_DIR/app.py" "$APP_DIR/requirements.txt"
get app-bundle | base64 -d | tar -xz -C "$APP_DIR"

# Database settings. db-password is removed from metadata after the first boot,
# so only write .env while it is still there.
if DB_PASSWORD="$(get db-password)"; then
  umask 077
  cat > "$APP_DIR/.env" <<EOF
DB_HOST=127.0.0.1
DB_PORT=3307
DB_NAME=$(get db-name)
DB_USER=$(get db-user)
DB_PASSWORD=$DB_PASSWORD
EOF
  umask 022
fi
chown -R trivia:trivia /opt/trivia
chmod 600 "$APP_DIR/.env"

[ -x "$VENV/bin/pip" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --no-cache-dir -r "$APP_DIR/requirements.txt"

if [ ! -x /usr/local/bin/cloud-sql-proxy ]; then
  curl -sfLo /usr/local/bin/cloud-sql-proxy \
    "https://storage.googleapis.com/cloud-sql-connectors/cloud-sql-proxy/$PROXY_VERSION/cloud-sql-proxy.linux.amd64"
  chmod +x /usr/local/bin/cloud-sql-proxy
fi

cat > /etc/systemd/system/cloud-sql-proxy.service <<EOF
[Unit]
Description=Cloud SQL Auth Proxy
After=network-online.target
Wants=network-online.target

[Service]
User=trivia
ExecStart=/usr/local/bin/cloud-sql-proxy --port 3307 $SQL_INSTANCE
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/trivia.service <<EOF
[Unit]
Description=Lights Out Trivia (gunicorn)
After=network-online.target cloud-sql-proxy.service
Wants=network-online.target cloud-sql-proxy.service

[Service]
User=trivia
WorkingDirectory=$APP_DIR
ExecStart=$VENV/bin/gunicorn --bind 0.0.0.0:80 --workers 2 --threads 4 --timeout 120 app:app
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable cloud-sql-proxy trivia
systemctl restart cloud-sql-proxy
sleep 3
systemctl restart trivia
sleep 3
echo "proxy: $(systemctl is-active cloud-sql-proxy)  app: $(systemctl is-active trivia)"
echo "health: $(curl -s -m 20 http://127.0.0.1/api/health || echo FAILED)"
echo "=== trivia startup done ==="
