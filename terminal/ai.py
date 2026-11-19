"""Gemini 구조화 출력(response_schema) 한 번 부르기. AI가 꺼져 있으면 None을 돌려준다.

연결은 둘 중 하나:
- Vertex AI(공개 서버): GOOGLE_GENAI_USE_VERTEXAI=true + GOOGLE_CLOUD_PROJECT(+ GOOGLE_CLOUD_LOCATION, 기본 global).
  키 없이 서버의 서비스 계정 권한으로 부른다. 요금은 GCP 결제 계정으로 나간다.
- AI Studio: GEMINI_API_KEY.
맥 개발 서버는 둘 다 없이 규칙 요약으로 돈다(공개 서버와 겹쳐 두 번 부르지 않게).
"""
from __future__ import annotations

import os
import re
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

_client = None


def _vertex() -> bool:
    return os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true", "yes")


def _mode() -> str | None:
    """'vertex'·'studio'·None. enabled()와 _get_client()가 같은 판단을 쓴다
    (Vertex 켬 표시만 있고 프로젝트가 없으면 AI Studio 키로 — 예전엔 켜짐으로 보고 KeyError가 났다)."""
    if _vertex() and os.environ.get("GOOGLE_CLOUD_PROJECT"):
        return "vertex"
    if os.environ.get("GEMINI_API_KEY"):
        return "studio"
    return None


def enabled() -> bool:
    return _mode() is not None


def model_name() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")


def _generation(model: str) -> int:
    """gemini-3.8-flash → 3. 모르는 이름이면 0."""
    m = re.match(r"gemini-(\d+)", model)
    return int(m.group(1)) if m else 0


def _get_client():
    global _client
    if _client is None:
        from google import genai  # AI를 켤 때만 불러온다

        opts = {"timeout": 90_000}  # ms. 한 번 막혀도 1분 갱신이 오래 멈추지 않게
        if _mode() == "vertex":
            _client = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"],
                                   location=os.environ.get("GOOGLE_CLOUD_LOCATION", "global"), http_options=opts)
        else:  # vertexai=False: 셸에 GOOGLE_GENAI_USE_VERTEXAI가 남아 있어도 키로 부른다
            _client = genai.Client(vertexai=False, api_key=os.environ["GEMINI_API_KEY"], http_options=opts)
    return _client


def structured(prompt: str, schema: type[T]) -> T | None:
    if not enabled():
        return None
    model = model_name()
    config = {"response_mime_type": "application/json", "response_schema": schema}
    if _generation(model) >= 3:
        # 요약·번역엔 깊은 생각이 필요 없다. low면 생각 토큰(출력 요금)이 거의 0. 빈 값이면 모델 기본값.
        # temperature는 정하지 않는다: Gemini 3은 기본값(1.0)을 권하고, 낮추면 되풀이·품질 저하가 날 수 있다
        thinking = os.environ.get("GEMINI_THINKING", "low")
        if thinking:
            config["thinking_config"] = {"thinking_level": thinking}
    else:
        config["temperature"] = 0.2  # 2.x 모델은 thinking_level을 받지 않는다(400)
    resp = _get_client().models.generate_content(model=model, contents=prompt, config=config)
    parsed = resp.parsed
    if isinstance(parsed, schema):
        return parsed
    return schema.model_validate_json(resp.text)
