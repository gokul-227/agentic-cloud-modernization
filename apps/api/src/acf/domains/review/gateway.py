"""Model gateway (decision D-6).

Customer code and documents are only sent to providers whose API terms exclude training on
customer data. Providers are tried in order; all speak the OpenAI chat-completions protocol.
When none is configured the AI-based review areas are reported as not analysed — never faked.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import httpx

from acf.config import Settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str


class NoModelAvailable(RuntimeError):
    pass


def providers(settings: Settings) -> list[Provider]:
    out = []
    if settings.groq_api_key:
        out.append(
            Provider(
                "groq", "https://api.groq.com/openai/v1", settings.groq_api_key.get_secret_value(), settings.groq_model
            )
        )
    if settings.cloudflare_account_id and settings.cloudflare_ai_token:
        out.append(
            Provider(
                "cloudflare",
                f"https://api.cloudflare.com/client/v4/accounts/{settings.cloudflare_account_id}/ai/v1",
                settings.cloudflare_ai_token.get_secret_value(),
                settings.cloudflare_model,
            )
        )
    if settings.ollama_url:
        out.append(Provider("ollama", settings.ollama_url.rstrip("/") + "/v1", "ollama", settings.ollama_model))
    return out


def _extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no JSON object in model output")
    return json.loads(text[start : end + 1])


async def complete_json(settings: Settings, system: str, user: str, *, max_tokens: int = 6000) -> tuple[dict, str]:
    """Return (parsed JSON, provider/model used)."""
    errors = []
    async with httpx.AsyncClient(timeout=180) as client:
        for p in providers(settings):
            try:
                r = await client.post(
                    f"{p.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {p.api_key}"},
                    json={
                        "model": p.model,
                        "temperature": 0.2,
                        "max_tokens": max_tokens,
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    },
                )
                if r.status_code >= 400:
                    err = r.json().get("error", {}) if "json" in r.headers.get("content-type", "") else {}
                    msg = (
                        err.get("code") or err.get("type") or r.text[:120] if isinstance(err, dict) else str(err)[:120]
                    )
                    raise ValueError(f"HTTP {r.status_code} {msg}")
                content = r.json()["choices"][0]["message"]["content"]
                return _extract_json(content), f"{p.name}:{p.model}"
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                log.warning("model provider %s failed: %s", p.name, exc)
                errors.append(f"{p.name}: {str(exc)[:160]}")
    raise NoModelAvailable("; ".join(errors) or "no model provider configured")
