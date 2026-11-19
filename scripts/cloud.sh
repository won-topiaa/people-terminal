#!/bin/bash
# 공개 서버(GCE workers-terminal · 서울) 관리. 접속은 IAP 터널로만 하고, 들어오는 포트는 열지 않는다.
# 공개 주소는 Cloudflare Tunnel(workers-tunnel.service)이 127.0.0.1:8787로 중계한다.
#
#   scripts/cloud.sh setup     처음 한 번: 코드 올리기 + 파이썬·의존성·서비스 설치
#   scripts/cloud.sh deploy    코드 올리기(커밋한 것만). requirements.txt가 바뀌었으면 의존성도
#   scripts/cloud.sh env       .env의 키(ECOS_KEY·GEMINI_*)만 골라 서버에 넣고 다시 켬
#   scripts/cloud.sh tunnel    .env의 CLOUDFLARE_TUNNEL_TOKEN으로 Cloudflare Tunnel 설치·실행
#   scripts/cloud.sh status    서비스 상태·마지막 갱신 시각·메모리
#   scripts/cloud.sh log [줄]  서버 기록
#   scripts/cloud.sh ssh       서버 접속
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
G="${GCLOUD_BIN:-$HOME/google-cloud-sdk/bin/gcloud}"
GCP=ai-creater-assistant-512012
VM=workers-terminal
ZONE=asia-northeast3-a
APP=/opt/workers-terminal
cd "$ROOT"

ssh_() { "$G" compute ssh "$VM" --zone "$ZONE" --project "$GCP" --tunnel-through-iap --quiet --command "$1"; }
scp_() { "$G" compute scp --zone "$ZONE" --project "$GCP" --tunnel-through-iap --quiet "$@"; }
health() {
  ssh_ "for i in \$(seq 1 60); do curl -sf http://127.0.0.1:8787/api/health && echo && exit 0; sleep 3; done; echo '응답 없음'; sudo journalctl -u workers-terminal -n 30 --no-pager; exit 1"
}

upload_code() {
  [ -z "$(git status --porcelain -- . ':!data/semi')" ] || echo "주의: 커밋하지 않은 변경은 올라가지 않습니다(git archive HEAD)."
  local tgz; tgz=$(mktemp -t workers-terminal).tgz
  git archive --format=tar.gz -o "$tgz" HEAD
  scp_ "$tgz" "$VM:/tmp/app.tgz"
  rm -f "$tgz"
  # 덮어 풀기: data/cache(마지막 브리핑·급변 표시)와 .env는 그대로 남는다
  ssh_ "sudo mkdir -p $APP/app && sudo tar -xzf /tmp/app.tgz -C $APP/app && rm -f /tmp/app.tgz"
  echo "올림: $(git log --oneline -1)"
}

case "${1:-status}" in
setup)
  upload_code
  ssh_ "sudo bash $APP/app/deploy/gce/setup.sh"
  ssh_ "sha256sum $APP/app/requirements.txt | sudo tee $APP/.req.sha >/dev/null"
  health
  ;;
deploy)
  upload_code
  if ssh_ "sha256sum $APP/app/requirements.txt | cmp -s - $APP/.req.sha"; then
    ssh_ "sudo install -m 644 $APP/app/deploy/gce/workers-terminal.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl restart workers-terminal"
  else
    echo "requirements.txt가 바뀌어 의존성도 설치합니다"
    ssh_ "sudo bash $APP/app/deploy/gce/setup.sh && sha256sum $APP/app/requirements.txt | sudo tee $APP/.req.sha >/dev/null"
  fi
  health
  ;;
env)
  tmp=$(mktemp); chmod 600 "$tmp"
  grep -E '^(ECOS_KEY|GEMINI_API_KEY|GEMINI_MODEL|TERMINAL_ORIGINS)=' .env > "$tmp" || true
  echo "서버에 넣는 키: $(cut -d= -f1 "$tmp" | tr '\n' ' ')"
  scp_ "$tmp" "$VM:/tmp/app.env"; rm -f "$tmp"
  ssh_ "sudo install -o root -g terminal -m 640 /tmp/app.env $APP/app/.env && rm -f /tmp/app.env && sudo systemctl restart workers-terminal"
  health
  ;;
tunnel)
  grep -qE '^CLOUDFLARE_TUNNEL_TOKEN=.+' .env || { echo ".env에 CLOUDFLARE_TUNNEL_TOKEN이 없습니다(README의 '공개 서버' 참고)"; exit 1; }
  tmp=$(mktemp); chmod 600 "$tmp"
  grep -E '^CLOUDFLARE_TUNNEL_TOKEN=' .env | head -1 | cut -d= -f2- > "$tmp"
  scp_ "$tmp" "$VM:/tmp/workers-tunnel.token"; rm -f "$tmp"
  ssh_ "sudo bash $APP/app/deploy/gce/tunnel.sh"
  ;;
status)
  ssh_ "echo \"서버 \$(systemctl is-active workers-terminal) · 터널 \$(systemctl is-active workers-tunnel 2>/dev/null || true)\"; curl -sf http://127.0.0.1:8787/api/health; echo; free -m | awk 'NR==2{print \"메모리 사용 \"\$3\"MB / \"\$2\"MB\"}'"
  ;;
log)
  ssh_ "sudo journalctl -u workers-terminal -n ${2:-50} --no-pager"
  ;;
ssh)
  "$G" compute ssh "$VM" --zone "$ZONE" --project "$GCP" --tunnel-through-iap
  ;;
*) sed -n '2,12p' "$0"; exit 2 ;;
esac
