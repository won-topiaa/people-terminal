#!/bin/sh
# 맥에서 터미널 서버를 늘 켜 둔다(launchd). 로그인하면 켜지고, 꺼지면 30초 뒤 다시 켠다.
#
#   scripts/autostart.sh install     등록하고 지금 켬(이미 있으면 새로 등록)
#   scripts/autostart.sh uninstall   끄고 등록 해제
#   scripts/autostart.sh status      켜져 있는지, 마지막 갱신 시각
#   scripts/autostart.sh restart     코드를 고친 뒤 다시 켬
#
# 등록 파일은 ~/Library/LaunchAgents/local.workers-terminal.plist(저장소 밖), 기록은 ~/Library/Logs/workers-terminal.log.
set -eu
LABEL=local.workers-terminal
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/workers-terminal.log"
PORT=${PORT:-8787}
DOMAIN="gui/$(id -u)"
xml() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

health() {
  i=0
  while [ $i -lt 60 ]; do
    if out=$(curl -sf "http://127.0.0.1:$PORT/api/health" 2>/dev/null); then echo "켜짐: $out"; return 0; fi
    i=$((i + 1)); sleep 2
  done
  echo "2분 안에 응답이 없습니다. 기록: $LOG"; tail -20 "$LOG" 2>/dev/null; return 1
}

case "${1:-status}" in
install)
  [ -x "$ROOT/.venv/bin/python" ] || { echo ".venv가 없습니다: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
  mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(xml "$ROOT/.venv/bin/python")</string>
    <string>-m</string><string>uvicorn</string><string>server:app</string>
    <string>--host</string><string>127.0.0.1</string>
    <string>--port</string><string>$PORT</string>
    <string>--no-access-log</string>
  </array>
  <key>WorkingDirectory</key><string>$(xml "$ROOT")</string>
  <key>EnvironmentVariables</key>
  <dict><key>PYTHONUNBUFFERED</key><string>1</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$(xml "$LOG")</string>
  <key>StandardErrorPath</key><string>$(xml "$LOG")</string>
</dict>
</plist>
EOF
  plutil -lint "$PLIST" >/dev/null
  # bootout은 끝나기 전에 돌아온다. 바로 bootstrap하면 'Bootstrap failed: 5'가 나서, 내려갈 때까지(최대 10초) 기다린다
  if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    for _ in $(seq 1 20); do launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1 || break; sleep 0.5; done
  fi
  launchctl bootstrap "$DOMAIN" "$PLIST"
  echo "등록함: $PLIST"
  health
  ;;
uninstall)
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "끄고 등록 해제함"
  ;;
restart)
  launchctl kickstart -k "$DOMAIN/$LABEL"
  health
  ;;
status)
  if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
    launchctl print "$DOMAIN/$LABEL" | grep -E '^\s*(state|pid|last exit code) ' | sed 's/^[[:space:]]*//'
    curl -sf "http://127.0.0.1:$PORT/api/health" && echo || echo "응답 없음(기록: $LOG)"
  else
    echo "등록 안 됨(scripts/autostart.sh install)"
  fi
  ;;
*) echo "쓰는 법: $0 install|uninstall|status|restart"; exit 2 ;;
esac
