"""Gemini 구조화 출력(response_schema) 한 번 부르기. 키가 없으면 None을 돌려준다."""
from __future__ import annotations

import os
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


def enabled() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY"))


def model_name() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")


def structured(prompt: str, schema: type[T]) -> T | None:
    if not enabled():
        return None
    from google import genai  # 키가 있을 때만 불러온다

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    resp = client.models.generate_content(
        model=model_name(),
        contents=prompt,
        config={"response_mime_type": "application/json", "response_schema": schema, "temperature": 0.2},
    )
    parsed = resp.parsed
    if isinstance(parsed, schema):
        return parsed
    return schema.model_validate_json(resp.text)
