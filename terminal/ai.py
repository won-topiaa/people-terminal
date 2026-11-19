"""Gemini 구조화 출력(response_schema) 한 번 부르기. AI가 꺼져 있으면 None을 돌려준다.

연결은 둘 중 하나:
- Vertex AI(공개 서버): GOOGLE_GENAI_USE_VERTEXAI=true + GOOGLE_CLOUD_PROJECT(+ GOOGLE_CLOUD_LOCATION, 기본 global).
  키 없이 서버의 서비스 계정 권한으로 부른다. 요금은 GCP 결제 계정으로 나간다.
- AI Studio: GEMINI_API_KEY.
맥 개발 서버는 둘 다 없이 규칙 요약으로 돈다(공개 서버와 겹쳐 두 번 부르지 않게).
"""
from __future__ import annotations

import os
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

_client = None


def _vertex() -> bool:
    return os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true", "yes")


def enabled() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY")) or (_vertex() and bool(os.environ.get("GOOGLE_CLOUD_PROJECT")))


def model_name() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")


def _get_client():
    global _client
    if _client is None:
        from google import genai  # AI를 켤 때만 불러온다

        opts = {"timeout": 90_000}  # ms. 한 번 막혀도 1분 갱신이 오래 멈추지 않게
        if _vertex():
            _client = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"],
                                   location=os.environ.get("GOOGLE_CLOUD_LOCATION", "global"), http_options=opts)
        else:
            _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=opts)
    return _client


def structured(prompt: str, schema: type[T]) -> T | None:
    if not enabled():
        return None
    config = {"response_mime_type": "application/json", "response_schema": schema, "temperature": 0.2}
    # 요약·번역엔 깊은 생각이 필요 없다. low면 생각 토큰(출력 요금)이 거의 0. 빈 값이면 모델 기본값
    thinking = os.environ.get("GEMINI_THINKING", "low")
    if thinking:
        config["thinking_config"] = {"thinking_level": thinking}
    resp = _get_client().models.generate_content(model=model_name(), contents=prompt, config=config)
    parsed = resp.parsed
    if isinstance(parsed, schema):
        return parsed
    return schema.model_validate_json(resp.text)
