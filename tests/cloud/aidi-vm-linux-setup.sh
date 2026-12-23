#!/usr/bin/env bash
# Настройка стенда aidi-vm-linux (CloudCore, Debian 13): OpenCode CLI и MCP-серверы по реестру ai-native-deploy.
# Запуск на стенде от root: bash aidi-vm-linux-setup.sh [каталог с файлами ai-native-deploy]
# Секреты не печатаются. Скрипт идемпотентен.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
SRC="${1:-/opt/ai-native-deploy}"
NODE_VERSION=22.24.0
GITEA_VERSION=28.5.0
OPENCODE_VERSION=2.6.6

echo "== система"
apt-get update -qq
apt-get install -y -qq --no-install-recommends curl git ca-certificates jq python3 python3-venv xz-utils unzip
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
fi
free -m | sed -n '1,2p'

echo "== Node.js"
if [ ! -x /usr/local/bin/node ]; then
  curl -fsSL -o /tmp/node.tar.xz "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz"
  (cd /tmp && curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/SHASUMS256.txt" \
     | grep " node-v${NODE_VERSION}-linux-x64.tar.xz\$" \
     | sed "s#node-v${NODE_VERSION}-linux-x64.tar.xz#node.tar.xz#" | sha256sum -c -)
  tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1
fi
echo "node $(node --version), npm $(npm --version)"

echo "== файлы офиса (раскладка образа)"
install -d -m 755 /opt/office/bin /opt/office/mcp
install -m 755 "${SRC}/platform/office/bin/office-mcp" /opt/office/bin/office-mcp
install -m 644 "${SRC}/platform/office/mcp/registry.json" "${SRC}/platform/office/mcp/probe.py" /opt/office/mcp/
install -d -m 700 /root/.config/office-mcp

echo "== пользователь для ssh-mcp"
id mcp >/dev/null 2>&1 || useradd -m -s /bin/bash mcp
[ -f /root/.config/office-mcp/mcp_id_ed25519 ] || ssh-keygen -t ed25519 -N '' -f /root/.config/office-mcp/mcp_id_ed25519 -q
[ -f /root/.config/office-mcp/mcp_wrong_id_ed25519 ] || ssh-keygen -t ed25519 -N '' -f /root/.config/office-mcp/mcp_wrong_id_ed25519 -q
install -d -m 700 -o mcp -g mcp /home/mcp/.ssh
install -m 600 -o mcp -g mcp /root/.config/office-mcp/mcp_id_ed25519.pub /home/mcp/.ssh/authorized_keys

echo "== Gitea"
id git >/dev/null 2>&1 || useradd -m -s /bin/bash git
if [ ! -x /usr/local/bin/gitea ]; then
  curl -fsSL -o /usr/local/bin/gitea "https://dl.gitea.com/gitea/${GITEA_VERSION}/gitea-${GITEA_VERSION}-linux-amd64"
  curl -fsSL "https://dl.gitea.com/gitea/${GITEA_VERSION}/gitea-${GITEA_VERSION}-linux-amd64.sha256" \
    | sed "s#  .*#  /usr/local/bin/gitea#" | sha256sum -c -
  chmod 755 /usr/local/bin/gitea
fi
install -d -o git -g git /opt/gitea/data /opt/gitea/custom/conf /opt/gitea/log
if [ ! -s /opt/gitea/custom/conf/app.ini ]; then
  secret_key="$(/usr/local/bin/gitea generate secret SECRET_KEY)"
  internal_token="$(/usr/local/bin/gitea generate secret INTERNAL_TOKEN)"
  cat > /opt/gitea/custom/conf/app.ini <<EOF
APP_NAME = Stand Gitea
RUN_USER = git
RUN_MODE = prod
WORK_PATH = /opt/gitea

[database]
DB_TYPE = sqlite3
PATH = /opt/gitea/data/gitea.db

[repository]
ROOT = /opt/gitea/data/repositories

[server]
DOMAIN = 127.0.0.1
HTTP_ADDR = 127.0.0.1
HTTP_PORT = 3000
ROOT_URL = http://127.0.0.1:3000/
OFFLINE_MODE = true

[security]
INSTALL_LOCK = true
SECRET_KEY = ${secret_key}
INTERNAL_TOKEN = ${internal_token}

[service]
DISABLE_REGISTRATION = true
REQUIRE_SIGNIN_VIEW = false

[log]
MODE = file
LEVEL = Info
ROOT_PATH = /opt/gitea/log
EOF
  chown git:git /opt/gitea/custom/conf/app.ini
fi
if ! pgrep -u git -f 'gitea web' >/dev/null; then
  runuser -u git -- env GITEA_WORK_DIR=/opt/gitea nohup /usr/local/bin/gitea web >/opt/gitea/log/stdout.log 2>&1 &
fi
for _ in $(seq 1 60); do
  if curl -fsS -m 3 http://127.0.0.1:3000/api/v1/version >/dev/null 2>&1; then break; fi
  sleep 2
done
echo "gitea: $(curl -fsS -m 5 http://127.0.0.1:3000/api/v1/version)"

echo "== администратор Gitea и токен"
if [ ! -s /root/.config/office-mcp/gitea-admin.password ]; then
  head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' > /root/.config/office-mcp/gitea-admin.password
  chmod 600 /root/.config/office-mcp/gitea-admin.password
fi
if ! runuser -u git -- env GITEA_WORK_DIR=/opt/gitea /usr/local/bin/gitea admin user list 2>/dev/null | grep -q mcpadmin; then
  runuser -u git -- env GITEA_WORK_DIR=/opt/gitea /usr/local/bin/gitea admin user create --admin --username mcpadmin \
    --password "$(cat /root/.config/office-mcp/gitea-admin.password)" --email mcpadmin@example.invalid --must-change-password=false >/dev/null
else
  runuser -u git -- env GITEA_WORK_DIR=/opt/gitea /usr/local/bin/gitea admin user change-password --username mcpadmin \
    --password "$(cat /root/.config/office-mcp/gitea-admin.password)" --must-change-password=false >/dev/null
fi
if [ ! -s /root/.config/office-mcp/gitea.token ]; then
  curl -fsS -u "mcpadmin:$(cat /root/.config/office-mcp/gitea-admin.password)" -H 'Content-Type: application/json' \
    -d '{"name":"office-mcp","scopes":["all"]}' http://127.0.0.1:3000/api/v1/users/mcpadmin/tokens \
    | jq -r '.sha1' > /root/.config/office-mcp/gitea.token
  chmod 600 /root/.config/office-mcp/gitea.token
fi
curl -fsS -o /dev/null -u "mcpadmin:$(cat /root/.config/office-mcp/gitea-admin.password)" -H 'Content-Type: application/json' \
  -d '{"name":"mcp-probe","private":true,"auto_init":true}' http://127.0.0.1:3000/api/v1/user/repos || true

echo "== OpenCode CLI ${OPENCODE_VERSION}"
if [ ! -x /usr/local/bin/opencode ]; then
  install -d -m 755 /opt/opencode-cli
  curl -fsSL -o /tmp/opencode.tar.gz "https://github.com/anomalyco/opencode/releases/download/v${OPENCODE_VERSION}/opencode-linux-x64.tar.gz"
  tar -xzf /tmp/opencode.tar.gz -C /opt/opencode-cli
  install -m 755 /opt/opencode-cli/opencode /usr/local/bin/opencode
fi
echo "opencode: $(/usr/local/bin/opencode --version 2>&1 | head -1)"

echo "== готово"
