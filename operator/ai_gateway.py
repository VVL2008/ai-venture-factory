"""Необязательный OpenAI-совместимый шлюз. По умолчанию выключен."""
from __future__ import annotations
import json
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from feature_flags import FeatureFlags, FeatureDisabled

MAX_PROMPT_CHARS = 12000
MAX_OUTPUT_TOKENS = 1200

def complete(prompt: str, system_prompt: str = "Ты помощник сервиса КаталогПрофи. Не выдумывай факты.") -> str:
    FeatureFlags.from_env().require("ai")
    key = os.environ.get("AI_API_KEY", "").strip()
    base = os.environ.get("AI_API_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("AI_MODEL", "").strip()
    if not key or not model or not base.startswith("https://"):
        raise FeatureDisabled("Не настроены HTTPS endpoint, ключ и модель AI-провайдера.")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError("Запрос пуст или превышает допустимую длину.")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt[:2000]},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": MAX_OUTPUT_TOKENS,
        "temperature": 0.2,
    }
    request = Request(
        base + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read(2_000_000).decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError("AI-провайдер вернул HTTP " + str(exc.code)) from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("AI-провайдер временно недоступен: " + type(exc).__name__) from None
    try:
        answer = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("Неожиданный формат ответа AI-провайдера.") from None
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("AI-провайдер вернул пустой ответ.")
    return answer[:12000]
