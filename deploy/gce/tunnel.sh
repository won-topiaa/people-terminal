#!/bin/bash
# Cloudflare Tunnel(cloudflared)을 설치해 서비스로 띄운다. scripts/cloud.sh tunnel이 root로 부른다.
# 서버는 127.0.0.1:8787에만 열려 있고, cloudflared가 Cloudflare 쪽으로 나가는 연결로 공개 주소를 중계한다(들어오는 포트 안 엶).
# 토큰은 /tmp/workers-tunnel.token(cloud.sh가 올림)에서 읽어 root 전용 파일로 옮기고 지운다. 출력하지 않는다.
set -euo pipefail
SRC=/tmp/workers-tunnel.token
[[ -s "$SRC" ]] || { echo "토큰 파일이 없습니다"; exit 1; }
if ! command -v cloudflared >/dev/null; then
  mkdir -p --mode=0755 /usr/share/keyrings
  curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg
  for suite in any bookworm; do
    echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared $suite main" > /etc/apt/sources.list.d/cloudflared.list
    if apt-get update -qq && apt-get install -y -qq cloudflared >/dev/null; then break; fi
  done
fi
# 둘 다 실패하면 깨진 저장소 줄을 지운다(남겨 두면 다음 배포의 apt-get update가 실패해 배포가 멈춘다)
command -v cloudflared >/dev/null || { rm -f /etc/apt/sources.list.d/cloudflared.list; echo "cloudflared 설치 실패"; exit 1; }
install -d -m 700 /etc/workers-tunnel
umask 077
printf 'TUNNEL_TOKEN=%s\n' "$(tr -d '\r\n' < "$SRC")" > /etc/workers-tunnel/env
shred -u "$SRC" 2>/dev/null || rm -f "$SRC"
install -m 644 /opt/workers-terminal/app/deploy/gce/workers-tunnel.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable workers-tunnel.service >/dev/null
systemctl restart workers-tunnel.service
sleep 5
if systemctl is-active -q workers-tunnel.service; then
  echo "Cloudflare Tunnel 실행 중 ($(cloudflared --version | head -1))"
else
  journalctl -u workers-tunnel -n 20 --no-pager | sed -E 's/eyJ[A-Za-z0-9_=-]{20,}/[토큰]/g'
  exit 1
fi
