from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LLMConfig:
    base_url: str | None = None
    model: str | None = None
    api_key_env: str = "OPENAI_API_KEY"
    timeout: float = 60.0
    enabled: bool = True

    @property
    def cache_model(self) -> str:
        return self.model or "no-llm"

    def usable(self) -> bool:
        return bool(self.enabled and self.base_url and self.model and os.environ.get(self.api_key_env))


def call_openai_compatible(config: LLMConfig, prompt: str) -> dict[str, Any]:
    if not config.usable():
        raise RuntimeError("LLM is not configured")
    assert config.base_url is not None
    assert config.model is not None
    api_key = os.environ[config.api_key_env]
    url = config.base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": config.model,
        "messages": [
            {
                "role": "system",
                "content": "Convert clinical event payloads into concise LLM-style context messages. Return strict JSON only.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"LLM request failed: {exc}") from exc
    content = data["choices"][0]["message"]["content"]
    parsed = _parse_json_content(content)
    return {"raw_response": data, "content": content, "parsed": parsed}


def _parse_json_content(content: str) -> dict[str, Any]:
    stripped = content.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:].strip()
    value = json.loads(stripped)
    if not isinstance(value, dict):
        raise ValueError("LLM response JSON must be an object")
    return value
