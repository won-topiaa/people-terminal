#!/bin/bash
# 서버 설치·의존성 갱신. scripts/cloud.sh가 root로 부른다(코드는 미리 /opt/workers-terminal/app에 풀어 둠).
set -euo pipefail
APP=/opt/workers-terminal
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3-venv ca-certificates curl >/dev/null
id terminal >/dev/null 2>&1 || useradd --system --home-dir "$APP" --shell /usr/sbin/nologin terminal
# 메모리 1GB라 pip 설치·급한 순간을 대비해 스왑 1GB
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
[ -x "$APP/venv/bin/python" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q -r "$APP/app/requirements.txt"
install -d -o terminal -g terminal -m 750 "$APP/cache"  # TERMINAL_CACHE(서버가 쓰는 파일)
[ -f "$APP/app/.env" ] && chown root:terminal "$APP/app/.env" && chmod 640 "$APP/app/.env"
install -m 644 "$APP/app/deploy/gce/workers-terminal.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable workers-terminal.service >/dev/null
systemctl restart workers-terminal.service
echo "설치 끝 ($("$APP/venv/bin/python" --version))"
