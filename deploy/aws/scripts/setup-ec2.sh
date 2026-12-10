#!/bin/bash
# Installs and starts the Movie Rental app on an Ubuntu 24.04 EC2 instance:
#   nginx (port 80)  ->  gunicorn (127.0.0.1:8000, systemd service)  ->  MySQL
#
# Run it as root from a clone of the repository in /opt/movie-rental:
#
#   Option 1 — MySQL on the same instance:
#     sudo DB_MODE=local bash /opt/movie-rental/deploy/aws/scripts/setup-ec2.sh
#
#   Option 2 — Amazon RDS for MySQL:
#     sudo DB_MODE=rds DB_HOST=<rds-endpoint> DB_USER=admin DB_PASSWORD='<password>' \
#          bash /opt/movie-rental/deploy/aws/scripts/setup-ec2.sh
#
# Optional: LOAD_DEMO_DATA=0 skips the demo accounts (admin@example.com / Admin123! ...).
# Safe to run again (for example after a `git pull`): it updates the app and restarts it.
set -euo pipefail

DB_MODE=${DB_MODE:-local}
DB_NAME=${DB_NAME:-movie_rental}
LOAD_DEMO_DATA=${LOAD_DEMO_DATA:-1}
APP_DIR=$(cd "$(dirname "$0")/../../.." && pwd)
APP_USER=movierental
ENV_FILE="$APP_DIR/.env"

log() { echo -e "\n==> $*"; }

[ "$(id -u)" = 0 ] || { echo "Run as root (sudo)."; exit 1; }
[ -f "$APP_DIR/run.py" ] || { echo "Could not find the app in $APP_DIR"; exit 1; }

log "Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3-venv python3-pip nginx mysql-client curl openssl
[ "$DB_MODE" = local ] && apt-get install -y mysql-server

log "Creating the service user '$APP_USER'"
id "$APP_USER" &>/dev/null || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"

# Keep the existing SECRET_KEY (and local DB password) when the script runs again.
old() { [ -f "$ENV_FILE" ] && grep -E "^$1=" "$ENV_FILE" | cut -d= -f2- || true; }
SECRET_KEY=$(old SECRET_KEY); SECRET_KEY=${SECRET_KEY:-$(openssl rand -hex 32)}

if [ "$DB_MODE" = local ]; then
  log "Configuring the local MySQL server"
  systemctl enable --now mysql
  DB_HOST=localhost
  DB_USER=${DB_USER:-movie_user}
  DB_PASSWORD=${DB_PASSWORD:-$(old MYSQL_PASSWORD)}
  DB_PASSWORD=${DB_PASSWORD:-$(openssl rand -hex 16)}
  mysql <<SQL
CREATE DATABASE IF NOT EXISTS \`$DB_NAME\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '$DB_USER'@'localhost' IDENTIFIED BY '$DB_PASSWORD';
CREATE USER IF NOT EXISTS '$DB_USER'@'127.0.0.1' IDENTIFIED BY '$DB_PASSWORD';
ALTER USER '$DB_USER'@'localhost' IDENTIFIED BY '$DB_PASSWORD';
ALTER USER '$DB_USER'@'127.0.0.1' IDENTIFIED BY '$DB_PASSWORD';
GRANT ALL PRIVILEGES ON \`$DB_NAME\`.* TO '$DB_USER'@'localhost';
GRANT ALL PRIVILEGES ON \`$DB_NAME\`.* TO '$DB_USER'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL
  SSL_LINE=""
elif [ "$DB_MODE" = rds ]; then
  : "${DB_HOST:?Set DB_HOST to the RDS endpoint}"
  : "${DB_PASSWORD:?Set DB_PASSWORD to the RDS master password}"
  DB_USER=${DB_USER:-admin}
  log "Downloading the Amazon RDS CA bundle (TLS to the database)"
  curl -fsSL https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o "$APP_DIR/rds-ca.pem"
  SSL_LINE="MYSQL_SSL_CA=$APP_DIR/rds-ca.pem"
  log "Checking that $DB_HOST:3306 is reachable (security groups!)"
  timeout 10 bash -c "</dev/tcp/$DB_HOST/3306" || { echo "Cannot reach $DB_HOST:3306 — check the DB security group and route tables."; exit 1; }
else
  echo "DB_MODE must be 'local' or 'rds'"; exit 1
fi

log "Writing $ENV_FILE"
cat > "$ENV_FILE" <<EOF
FLASK_APP=run.py
SECRET_KEY=$SECRET_KEY
MYSQL_HOST=$DB_HOST
MYSQL_PORT=3306
MYSQL_USER=$DB_USER
MYSQL_PASSWORD=$DB_PASSWORD
MYSQL_DATABASE=$DB_NAME
$SSL_LINE
EOF
chmod 600 "$ENV_FILE"

log "Creating the Python virtual environment"
[ -d "$APP_DIR/.venv" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

log "Creating the database tables and loading the catalog"
FLASK="sudo -u $APP_USER $APP_DIR/.venv/bin/flask --app run.py"
cd "$APP_DIR"
[ "$DB_MODE" = rds ] && $FLASK create-db
$FLASK init-db
if [ "$LOAD_DEMO_DATA" = 1 ]; then $FLASK seed --demo-data; else $FLASK seed --no-demo-data; fi

log "Installing the systemd service (gunicorn)"
cat > /etc/systemd/system/movie-rental.service <<EOF
[Unit]
Description=Movie Rental (gunicorn)
After=network-online.target mysql.service
Wants=network-online.target

[Service]
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/gunicorn --bind 127.0.0.1:8000 --workers 2 --access-logfile - run:app
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable movie-rental
systemctl restart movie-rental

log "Configuring nginx (port 80 -> gunicorn, /static served directly)"
cat > /etc/nginx/sites-available/movie-rental <<EOF
server {
    listen 80 default_server;
    server_name _;
    client_max_body_size 5m;

    location /static/ {
        alias $APP_DIR/app/static/;
        expires 7d;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF
ln -sf /etc/nginx/sites-available/movie-rental /etc/nginx/sites-enabled/movie-rental
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl restart nginx

log "Waiting for the app"
for _ in $(seq 1 20); do
  if curl -fsS http://127.0.0.1/healthz >/dev/null 2>&1; then
    TOKEN=$(curl -fsS -X PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 60" || true)
    IP=$(curl -fsS -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4 || echo "<public-ip>")
    log "Done. Open http://$IP/"
    exit 0
  fi
  sleep 2
done
echo "The app did not answer on /healthz. Check: journalctl -u movie-rental -n 50"
exit 1
