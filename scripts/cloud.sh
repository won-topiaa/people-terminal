#!/bin/bash
# 공개 서버(GCE workers-terminal · 서울) 관리. 접속은 IAP 터널로만 하고, 들어오는 포트는 열지 않는다.
# 공개 주소는 Cloudflare Tunnel(workers-tunnel.service)이 127.0.0.1:8787로 중계한다.
#
#   scripts/cloud.sh setup     처음 한 번: 코드 올리기 + 파이썬·의존성·서비스 설치
#   scripts/cloud.sh deploy    코드 올리기(커밋한 것만). requirements.txt가 바뀌었으면 의존성도
#   scripts/cloud.sh env       .env의 허용된 키(ECOS_KEY·DART_KEY·GEMINI_*·ANTHROPIC_API_KEY·TE_*·TERMINAL_ORIGINS·COMMUNITY_GOOGLE_CLIENT_ID·X_*)만 골라 서버 .env를 바꾸고 다시 켬
#   scripts/cloud.sh ai-key    .env의 ANTHROPIC_API_KEY만 서버 .env에 넣거나 바꾸고 다시 켬(다른 줄은 그대로)
#   scripts/cloud.sh tunnel    .env의 CLOUDFLARE_TUNNEL_TOKEN으로 Cloudflare Tunnel 설치·실행
#   scripts/cloud.sh status    서비스 상태·마지막 갱신 시각·메모리
#   scripts/cloud.sh log [줄]  서버 기록
#   scripts/cloud.sh inbox [건] 받은 문의(최근 20건). 이메일이 들어 있으니 밖으로 옮기지 않는다
#   scripts/cloud.sh ssh       서버 접속
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
G="${GCLOUD_BIN:-$HOME/google-cloud-sdk/bin/gcloud}"
GCP=ai-creater-assistant-512012
VM=workers-terminal
ZONE=asia-northeast3-a
APP=/opt/workers-terminal
cd "$ROOT"
# 올릴 묶음·키 파일은 이 폴더에만 만들고, 중간에 실패해도 끝날 때 지운다(키가 $TMPDIR에 남지 않게)
TMPD=$(mktemp -d)
trap 'rm -rf "$TMPD"' EXIT

ssh_() { "$G" compute ssh "$VM" --zone "$ZONE" --project "$GCP" --tunnel-through-iap --quiet --command "$1"; }
scp_() { "$G" compute scp --zone "$ZONE" --project "$GCP" --tunnel-through-iap --quiet "$@"; }
health() {
  ssh_ "for i in \$(seq 1 60); do curl -sf http://127.0.0.1:8787/api/health && echo && exit 0; sleep 3; done; echo '응답 없음'; sudo journalctl -u workers-terminal -n 30 --no-pager; exit 1"
}

upload_code() {
  [ -z "$(git status --porcelain -- . ':!data/semi')" ] || echo "주의: 커밋하지 않은 변경은 올라가지 않습니다(git archive HEAD)."
  git archive --format=tar.gz -o "$TMPD/app.tgz" HEAD
  scp_ "$TMPD/app.tgz" "$VM:/tmp/app.tgz"
  # 새 폴더에 풀고 통째로 바꿔 끼운다(지운 파일이 남지 않게). .env·data/cache는 unpack.sh가 옮긴다
  ssh_ "sudo rm -rf $APP/app.new && sudo mkdir -p $APP/app.new && sudo tar -xzf /tmp/app.tgz -C $APP/app.new && rm -f /tmp/app.tgz && sudo bash $APP/app.new/deploy/gce/unpack.sh"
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
  tmp="$TMPD/app.env"; (umask 077; : > "$tmp")
  grep -E '^(ECOS_KEY|DART_KEY|GEMINI_API_KEY|GEMINI_MODEL|GEMINI_THINKING|ANTHROPIC_API_KEY|TE_API_KEY|TE_CALENDAR_PUBLIC_DISPLAY|PT_AGENT_DATASETS|TERMINAL_ORIGINS|COMMUNITY_GOOGLE_CLIENT_ID|STATS_KEY|X_RELAY_SECRET|X_CLIENT_ID|X_CLIENT_SECRET|X_OAUTH2_REFRESH_TOKEN|X_API_KEY|X_API_SECRET|X_ACCESS_TOKEN|X_ACCESS_TOKEN_SECRET|X_DAILY_LIMIT)=' .env > "$tmp" || true
  echo "서버에 넣는 키: $(cut -d= -f1 "$tmp" | tr '\n' ' ')"
  scp_ "$tmp" "$VM:/tmp/app.env"
  ssh_ "sudo install -o root -g terminal -m 640 /tmp/app.env $APP/app/.env && rm -f /tmp/app.env && sudo systemctl restart workers-terminal"
  health
  ;;
ai-key)
  grep -qE '^ANTHROPIC_API_KEY=.+' .env || { echo ".env에 ANTHROPIC_API_KEY가 없습니다"; exit 1; }
  tmp="$TMPD/ai.env"; (umask 077; : > "$tmp")
  grep -E '^ANTHROPIC_API_KEY=' .env | tail -1 > "$tmp"
  scp_ "$tmp" "$VM:/tmp/ai.env"
  ssh_ "set -e; umask 077; { sudo grep -v '^ANTHROPIC_API_KEY=' $APP/app/.env 2>/dev/null || true; cat /tmp/ai.env; } > /tmp/app.env.new; rm -f /tmp/ai.env; sudo install -o root -g terminal -m 640 /tmp/app.env.new $APP/app/.env; rm -f /tmp/app.env.new; sudo systemctl restart workers-terminal"
  health
  ;;
tunnel)
  grep -qE '^CLOUDFLARE_TUNNEL_TOKEN=.+' .env || { echo ".env에 CLOUDFLARE_TUNNEL_TOKEN이 없습니다(README의 '공개 서버' 참고)"; exit 1; }
  tmp="$TMPD/tunnel.token"; (umask 077; : > "$tmp")
  grep -E '^CLOUDFLARE_TUNNEL_TOKEN=' .env | head -1 | cut -d= -f2- > "$tmp"
  scp_ "$tmp" "$VM:/tmp/workers-tunnel.token"
  ssh_ "sudo bash $APP/app/deploy/gce/tunnel.sh"
  ;;
status)
  ssh_ "echo \"서버 \$(systemctl is-active workers-terminal) · 터널 \$(systemctl is-active workers-tunnel 2>/dev/null || true)\"; curl -sf http://127.0.0.1:8787/api/health; echo; free -m | awk 'NR==2{print \"메모리 사용 \"\$3\"MB / \"\$2\"MB\"}'; echo \"방문 \$(sudo cat $APP/cache/visits.json 2>/dev/null | head -c 300)\"; echo \"문의 \$(sudo cat $APP/cache/inquiries.jsonl 2>/dev/null | wc -l)건\"; echo \"AI 비용 \$(sudo cat $APP/cache/ask_budget.json 2>/dev/null || echo 없음)\""
  ;;
inbox)
  ssh_ "sudo tail -n ${2:-20} $APP/cache/inquiries.jsonl 2>/dev/null || echo '받은 문의 없음'"
  ;;
log)
  ssh_ "sudo journalctl -u workers-terminal -n ${2:-50} --no-pager"
  ;;
ssh)
  "$G" compute ssh "$VM" --zone "$ZONE" --project "$GCP" --tunnel-through-iap
  ;;
*) sed -n '2,14p' "$0"; exit 2 ;;
esac
