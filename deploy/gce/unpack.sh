#!/bin/bash
# 새 코드(app.new, cloud.sh가 풀어 둠)로 통째로 바꾼다. scripts/cloud.sh가 root로 부른다.
# 덮어 풀기만 하면 저장소에서 지우거나 이름을 바꾼 파일이 서버에 남아 계속 서빙·import되므로, 폴더를 바꿔 끼운다.
# 서버에만 있는 것(.env, data/cache = 마지막 브리핑·급변 표시)은 새 폴더로 옮긴다. 직전 코드는 app.old에 다음 배포까지 둔다.
set -euo pipefail
APP=/opt/workers-terminal
NEW="$APP/app.new"
[[ -d "$NEW" ]] || { echo "새 코드($NEW)가 없습니다"; exit 1; }
rm -rf "$APP/app.old"
if [[ -d "$APP/app" ]]; then
  if [[ -f "$APP/app/.env" ]]; then cp -p "$APP/app/.env" "$NEW/.env"; fi
  if [[ -d "$APP/app/data/cache" ]]; then mkdir -p "$NEW/data"; cp -a "$APP/app/data/cache" "$NEW/data/"; fi
  mv "$APP/app" "$APP/app.old"
fi
mv "$NEW" "$APP/app"
