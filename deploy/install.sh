#!/bin/sh
# Run only as root on Chengdu, after uploading one git-archive release.
set -eu
release=$1
case "$release" in /opt/guandan/releases/*) ;; *) exit 2;; esac
test -f "$release/RELEASE.json"
if ! id guandan >/dev/null 2>&1; then useradd --system --home /var/lib/guandan --shell /usr/sbin/nologin guandan; fi
install -d -m 750 -o guandan -g guandan /var/lib/guandan /var/lib/guandan/logs /var/lib/guandan/private
install -d -m 750 -o root -g guandan /etc/guandan /opt/guandan/bin
if ! test -f /opt/guandan/venv/bin/python; then python3 -m venv /opt/guandan/venv; fi
/opt/guandan/venv/bin/pip install -r "$release/deploy/requirements.lock"
if ! test -f /etc/guandan/service.env; then
cat > /etc/guandan/service.env <<'EOF'
GUANDAN_SERVICE_DIR=/var/lib/guandan
GUANDAN_HTTPS=1
GUANDAN_EVAL_DB=/var/lib/guandan/history.sqlite
GUANDAN_SCENARIO_BANK=/var/lib/guandan/scenarios.json
GUANDAN_LLM_CACHE=/var/lib/guandan/cache.json
GUANDAN_LOG_DIR=/var/lib/guandan/logs
PYTHONUNBUFFERED=1
PYTHONDONTWRITEBYTECODE=1
EOF
chmod 640 /etc/guandan/service.env
chown root:guandan /etc/guandan/service.env
fi
if ! test -f /var/lib/guandan/app.sqlite; then
  cd "$release"
  runuser -u guandan -- /opt/guandan/venv/bin/python -m guandan.service.manage init --data /var/lib/guandan
fi
test -s /var/lib/guandan/private/master.key
test -s /var/lib/guandan/private/session.key
install -m 644 "$release/deploy/guandan.service" /etc/systemd/system/guandan.service
install -m 644 "$release/deploy/guandan-tunnel.service" /etc/systemd/system/guandan-tunnel.service
systemctl daemon-reload
if test -L /opt/guandan/current; then ln -sfn "$(readlink /opt/guandan/current)" /opt/guandan/previous; fi
ln -sfn "$release" /opt/guandan/current
systemctl enable guandan.service
systemctl restart guandan.service
sleep 3
curl --fail --silent http://127.0.0.1:8766/health
