#!/bin/bash
# 새 코드(app.new, cloud.sh가 풀어 둠)로 통째로 바꾼다. scripts/cloud.sh가 root로 부른다.
# 덮어 풀기만 하면 저장소에서 지우거나 이름을 바꾼 파일이 서버에 남아 계속 서빙·import되므로, 폴더를 바꿔 끼운다.
# 서버에만 있는 .env는 새 폴더로 옮긴다. 서버가 쓰는 파일은 코드 폴더 밖 $APP/cache(TERMINAL_CACHE)에 있어 옮길 필요가 없다.
# 직전 코드는 app.old에 다음 배포까지 둔다.
set -euo pipefail
APP=/opt/workers-terminal
NEW="$APP/app.new"
[[ -d "$NEW" ]] || { echo "새 코드($NEW)가 없습니다"; exit 1; }
rm -rf "$APP/app.old"
id terminal >/dev/null 2>&1 && install -d -o terminal -g terminal -m 750 "$APP/cache"
# 처음 한 번: 예전 자리(app/data/cache)의 파일을 cache로 옮긴다(이미 있는 건 덮지 않음). 옮긴 뒤 예전 자리는 지운다
if [[ -d "$APP/app/data/cache" ]] && compgen -G "$APP/app/data/cache/*" >/dev/null; then
  cp -an "$APP/app/data/cache/." "$APP/cache/"
  chown -R terminal:terminal "$APP/cache"
  rm -rf "$APP/app/data/cache"
fi
if [[ -d "$APP/app" ]]; then
  if [[ -f "$APP/app/.env" ]]; then cp -p "$APP/app/.env" "$NEW/.env"; fi
  mv "$APP/app" "$APP/app.old"
fi
mv "$NEW" "$APP/app"
