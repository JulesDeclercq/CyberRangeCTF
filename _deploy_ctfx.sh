#!/usr/bin/env bash
# CTFx deployment script for VM 10.20.238.211
# Run as root (via sudo). Deploys CTFx on port 9001 temporarily (9000 is the legacy controller).
set -euo pipefail

CTFX_DIR="/home/docker-runner/ctfx"
STAGING="/home/jules/ctfx-staging"
DR="docker-runner"
ENVF="$CTFX_DIR/.env"
DB_PASS="SCh7t4cvHQaDVRSfHLNJzJ9AmTlFV0tbFFYg2IrzkyoSUi40"   # MariaDB root (DB_ROOT_PASSWORD)
CTFX_DB_PASS="ctfx_vm_2026"

dr() {  # run a command as docker-runner with rootless docker env (env prepended in login shell)
    su - "$DR" -s /bin/bash -c "export XDG_RUNTIME_DIR=/run/user/1002 DOCKER_HOST=unix:///run/user/1002/docker.sock && $1"
}

echo "=== CTFx deployment (temp port 9001) ==="

# 1. Code
echo "[1/8] Syncing code to $CTFX_DIR ..."
if [ -d "$CTFX_DIR" ]; then
    rsync -a --delete --exclude '.venv' --exclude '.env' --exclude '__pycache__' "$STAGING/" "$CTFX_DIR/"
else
    mkdir -p "$CTFX_DIR"
    cp -r "$STAGING/." "$CTFX_DIR/"
fi
rm -rf "$CTFX_DIR/ctfx/tests"   # tests not needed in production
chown -R "$DR:$DR" "$CTFX_DIR"

# 2. MariaDB: ctfx database + user
echo "[2/8] Creating ctfx database + user in MariaDB ..."
dr "docker exec -i cyberrange-db mariadb -uroot -p'$DB_PASS'" <<EOF
CREATE DATABASE IF NOT EXISTS ctfx CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'ctfx'@'%' IDENTIFIED BY '$CTFX_DB_PASS';
GRANT ALL PRIVILEGES ON ctfx.* TO 'ctfx'@'%';
FLUSH PRIVILEGES;
EOF
echo "    ctfx database ready"

# 3. venv + deps
echo "[3/8] Creating venv + installing dependencies ..."
dr "python3.13 -m venv $CTFX_DIR/.venv"
dr "$CTFX_DIR/.venv/bin/pip install --quiet --upgrade pip"
dr "$CTFX_DIR/.venv/bin/pip install --quiet -r $CTFX_DIR/requirements.txt"
echo "    dependencies installed"

# 4. .env
if [ ! -f "$ENVF" ]; then
    echo "[4/8] Writing .env ..."
    SECRET=$(dr "$CTFX_DIR/.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(48))'")
    cat > "$ENVF" <<EOF
DATABASE_URL=mysql+aiomysql://ctfx:$CTFX_DB_PASS@127.0.0.1:3307/ctfx?charset=utf8mb4
SECRET_KEY=$SECRET
VIVES_DOMAINS=vives.be
HOST=127.0.0.1
PORT=9001
DOCKER_BIN=docker
DOCKER_COMMAND_TIMEOUT=30
DOCKER_LAUNCH_TIMEOUT=180
ORCHESTRATOR_POLL_SECONDS=30
TERMINAL_IDLE_TIMEOUT_SECONDS=1800
TERMINAL_MAX_PER_TEAM=5
EOF
    chown "$DR:$DR" "$ENVF"
    chmod 600 "$ENVF"
else
    echo "[4/8] .env already exists, keeping it"
fi

# 5. Alembic
echo "[5/8] Running alembic migrations ..."
dr "cd $CTFX_DIR && set -a && . ./.env && set +a && .venv/bin/alembic upgrade head"

# 6. Seed
echo "[6/8] Seeding challenges ..."
dr "cd $CTFX_DIR && set -a && . ./.env && set +a && .venv/bin/python -m ctfx.seed"

# 7. systemd unit
echo "[7/8] Installing ctfx.service ..."
cat > /etc/systemd/system/ctfx.service <<EOF
[Unit]
Description=CTFx cyber range platform
After=network-online.target

[Service]
Type=exec
User=$DR
Group=$DR
WorkingDirectory=$CTFX_DIR
Environment=PATH=/usr/local/bin:/usr/bin:/bin
Environment=DOCKER_HOST=unix:///run/user/1002/docker.sock
Environment=XDG_RUNTIME_DIR=/run/user/1002
ExecStart=$CTFX_DIR/.venv/bin/uvicorn ctfx.app:app --host 127.0.0.1 --port 9001
Restart=on-failure
RestartSec=5
NoNewPrivileges=false

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable ctfx.service

# 8. Start + smoke test
echo "[8/8] Starting ctfx service ..."
systemctl restart ctfx.service
sleep 4
systemctl is-active ctfx.service
HTTP=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:9001/login || true)
echo "    GET /login -> HTTP $HTTP"
if [ "$HTTP" != "200" ]; then
    echo "!!! smoke test failed — service log:"
    journalctl -u ctfx.service -n 30 --no-pager
    exit 1
fi

echo "=== Deployment complete: CTFx on 127.0.0.1:9001 ==="