"""출퇴근 3분 브리핑 터미널 — 수집·요약 파이프라인."""
import os
from pathlib import Path

# .env가 있으면 읽는다(이미 설정된 환경 변수가 우선). 키는 저장소에 올리지 않는다.
_env = Path(__file__).resolve().parent.parent / ".env"
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            if _v.strip():
                os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))
