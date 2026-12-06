"""Model gateway (decision D-6).

Customer code and documents are only sent to providers whose API terms exclude training on
customer data. Providers are tried in order; all speak the OpenAI chat-completions protocol.
When none is configured the AI-based review areas are reported as not analysed — never faked.

Groq's free tier allows ~8k tokens per minute, so Groq calls go through a process-wide serializer
that spaces them by estimated token use and honours the provider's rate-limit headers: a short
wait (under ``MAX_INLINE_WAIT`` seconds) happens in-call, a longer one falls through to the next
provider. Model output is parsed leniently and, if still invalid, re-asked once with the error.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass

import httpx

from acf.config import Settings

log = logging.getLogger(__name__)

# A smaller, fast Workers AI model tried after the main Cloudflare model (JSON mode supported).
CLOUDFLARE_FALLBACK_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
# Longest rate-limit wait done inside a call; longer resets fall through to the next provider.
MAX_INLINE_WAIT = 20.0
# Groq free-tier tokens per minute, used until the response headers report the real limit.
GROQ_DEFAULT_TPM = 8000


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str


class NoModelAvailable(RuntimeError):
    """All providers failed. ``rate_limited`` / ``invalid_output`` say why, so callers can retry later."""

    def __init__(self, message: str, *, rate_limited: bool = False, invalid_output: bool = False) -> None:
        super().__init__(message)
        self.rate_limited = rate_limited
        self.invalid_output = invalid_output

    @property
    def retryable(self) -> bool:
        return self.rate_limited or self.invalid_output


class _RateLimited(Exception):
    def __init__(self, message: str, wait: float | None) -> None:
        super().__init__(message)
        self.wait = wait


class _InvalidOutput(ValueError):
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
        base = f"https://api.cloudflare.com/client/v4/accounts/{settings.cloudflare_account_id}/ai/v1"
        token = settings.cloudflare_ai_token.get_secret_value()
        out.append(Provider("cloudflare", base, token, settings.cloudflare_model))
        if settings.cloudflare_model != CLOUDFLARE_FALLBACK_MODEL:
            out.append(Provider("cloudflare", base, token, CLOUDFLARE_FALLBACK_MODEL))
    if settings.ollama_url:
        out.append(Provider("ollama", settings.ollama_url.rstrip("/") + "/v1", "ollama", settings.ollama_model))
    return out


# --- rate limiting -------------------------------------------------------------------------------

_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")


def parse_duration(value: str | None) -> float | None:
    """Parse Groq-style durations ('3.09s', '1m26.4s', '450ms') or plain seconds ('7')."""
    if not value:
        return None
    v = value.strip()
    try:
        return max(0.0, float(v))
    except ValueError:
        pass
    parts = _DURATION.findall(v)
    if not parts:
        return None
    unit = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
    return sum(float(n) * unit[u] for n, u in parts)


def estimate_tokens(system: str, user: str, max_tokens: int) -> int:
    """Rough upper estimate of what a call counts against a tokens-per-minute budget."""
    return (len(system) + len(user)) // 3 + max_tokens // 2


class TokenBucket:
    """Process-wide serializer for one provider: one call at a time, spaced by estimated tokens and
    by what the provider's rate-limit headers report."""

    def __init__(self, tokens_per_minute: int) -> None:
        self.limit = tokens_per_minute
        self.tokens = float(tokens_per_minute)
        self.updated = time.monotonic()
        self.blocked_until = 0.0
        self._locks: dict[int, asyncio.Lock] = {}

    def lock(self) -> asyncio.Lock:
        # asyncio locks bind to one event loop; tests and restarts may use several.
        loop = id(asyncio.get_running_loop())
        if loop not in self._locks:
            self._locks = {loop: asyncio.Lock()}
        return self._locks[loop]

    def _refill(self) -> None:
        now = time.monotonic()
        self.tokens = min(self.limit, self.tokens + (now - self.updated) * self.limit / 60.0)
        self.updated = now

    def wait_for(self, need: int) -> float:
        """Seconds until ``need`` tokens are available (0 if now)."""
        self._refill()
        now = time.monotonic()
        wait = max(0.0, self.blocked_until - now)
        need = min(need, self.limit)
        if self.tokens < need:
            wait = max(wait, (need - self.tokens) * 60.0 / self.limit)
        return wait

    def spend(self, n: int) -> None:
        self._refill()
        self.tokens -= n

    def observe(self, headers: httpx.Headers) -> None:
        """Sync with x-ratelimit-* / retry-after headers."""
        limit = headers.get("x-ratelimit-limit-tokens")
        if limit and limit.isdigit():
            self.limit = int(limit)
        remaining = headers.get("x-ratelimit-remaining-tokens")
        if remaining and remaining.lstrip("-").isdigit():
            self.tokens = float(remaining)
            self.updated = time.monotonic()
        retry_after = parse_duration(headers.get("retry-after"))
        if retry_after:
            self.blocked_until = max(self.blocked_until, time.monotonic() + retry_after)

    def penalize(self, wait: float) -> None:
        """A 429: nothing goes out before the provider's reset (remaining tokens come from headers)."""
        self.blocked_until = max(self.blocked_until, time.monotonic() + wait)


_buckets: dict[str, TokenBucket] = {}


def bucket(provider: Provider) -> TokenBucket | None:
    if provider.name != "groq":
        return None
    return _buckets.setdefault(provider.name, TokenBucket(GROQ_DEFAULT_TPM))


def reset_rate_limits() -> None:
    _buckets.clear()


def _rate_limit_wait(r: httpx.Response) -> float | None:
    return parse_duration(r.headers.get("retry-after")) or parse_duration(r.headers.get("x-ratelimit-reset-tokens"))


# --- lenient JSON ---------------------------------------------------------------------------------


def _outermost_object(text: str) -> str:
    text = re.sub(r"```(?:json|JSON)?", "", text).strip()
    start = text.find("{")
    if start < 0:
        raise _InvalidOutput("no JSON object in model output")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return text[start:]  # unbalanced (truncated): the repair step closes it


def _repair(text: str) -> str:
    """Tolerant fix-ups: escape raw control characters inside strings, drop trailing commas, insert
    missing commas between adjacent values, and close strings/brackets left open by truncation."""
    out: list[str] = []
    stack: list[str] = []
    in_str = esc = False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            elif ch == "\n":
                out.append("\\n")
                continue
            elif ch in "\r\t":
                out.append("\\r" if ch == "\r" else "\\t")
                continue
            out.append(ch)
            continue
        if ch in "}]":
            while out and out[-1] in " \n\r\t":
                out.pop()
            if out and out[-1] == ",":
                out.pop()
            if stack:
                stack.pop()
            out.append(ch)
            continue
        if ch in '"{[':
            prev = next((c for c in reversed(out) if c not in " \n\r\t"), "")
            if prev and (prev in "}]" or (prev == '"' and ch != ":")) and stack:
                out.append(",")  # missing delimiter between two values
            if ch == '"':
                in_str = True
            else:
                stack.append("}" if ch == "{" else "]")
        out.append(ch)
    if in_str:
        out.append('"')
    s = "".join(out).rstrip()
    while s.endswith((",", ":")):
        s = s[:-1].rstrip()
    return s + "".join(reversed(stack))


def _fix_string_adjacency(text: str) -> str:
    """'"a" "b"' outside strings is a missing comma; ``_repair`` only sees it when not in a key."""
    return re.sub(r'"\s*\n\s*"', '",\n"', text)


def extract_json(text: str) -> dict:
    """Parse a JSON object from model output, tolerating fences, prose and common syntax slips."""
    raw = _outermost_object(text or "")
    errors = []
    for candidate in (raw, _repair(raw), _repair(_fix_string_adjacency(raw))):
        try:
            data = json.loads(candidate, strict=False)
        except json.JSONDecodeError as exc:
            errors.append(str(exc))
            continue
        if isinstance(data, dict):
            return data
        errors.append("model output is not a JSON object")
    raise _InvalidOutput(errors[0])


# Backward-compatible name.
_extract_json = extract_json


# --- calls ----------------------------------------------------------------------------------------


def _body(p: Provider, messages: list[dict], max_tokens: int) -> dict:
    body: dict[str, object] = {
        "model": p.model,
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    if "gpt-oss" in p.model:
        # Reasoning tokens count against max_tokens; low effort keeps room for the JSON itself.
        body["reasoning_effort"] = "low"
    return body


async def _post(client: httpx.AsyncClient, p: Provider, messages: list[dict], max_tokens: int) -> str:
    r = await client.post(
        f"{p.base_url}/chat/completions",
        headers={"Authorization": f"Bearer {p.api_key}"},
        json=_body(p, messages, max_tokens),
    )
    b = bucket(p)
    if b is not None:
        b.observe(r.headers)
    if r.status_code == 429:
        raise _RateLimited("HTTP 429 rate_limit_exceeded", _rate_limit_wait(r))
    if r.status_code >= 400:
        err = r.json().get("error", {}) if "json" in r.headers.get("content-type", "") else {}
        msg = err.get("code") or err.get("type") or r.text[:120] if isinstance(err, dict) else str(err)[:120]
        raise ValueError(f"HTTP {r.status_code} {msg}")
    choice = r.json()["choices"][0]
    content = choice["message"].get("content")
    if not content:
        raise _InvalidOutput(f"empty model output (finish_reason={choice.get('finish_reason')})")
    return str(content)


async def _call(client: httpx.AsyncClient, p: Provider, system: str, user: str, max_tokens: int) -> dict:
    """One provider: request, lenient parse, then a single repair re-ask with the parse error."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    content = await _post(client, p, messages, max_tokens)
    try:
        return extract_json(content)
    except _InvalidOutput as exc:
        log.info("model %s returned invalid JSON (%s); asking it to repair", p.model, exc)
        repair = [
            *messages,
            {"role": "assistant", "content": content[:8000]},
            {
                "role": "user",
                "content": f"Your reply was not valid JSON ({exc}). Return ONLY the corrected, complete JSON "
                "object with the same content, shortened if needed. No prose, no code fences.",
            },
        ]
        return extract_json(await _post(client, p, repair, max_tokens))


async def _groq_call(client: httpx.AsyncClient, p: Provider, system: str, user: str, max_tokens: int) -> dict:
    b = bucket(p)
    assert b is not None
    need = estimate_tokens(system, user, max_tokens)
    async with b.lock():
        for attempt in range(2):
            wait = b.wait_for(need)
            if wait > MAX_INLINE_WAIT:
                raise _RateLimited(f"HTTP 429 rate limited (tokens reset in {wait:.0f}s)", wait)
            if wait > 0:
                log.info("groq: waiting %.1fs for the token budget", wait)
                await asyncio.sleep(wait)
            b.spend(need)
            try:
                return await _call(client, p, system, user, max_tokens)
            except _RateLimited as exc:
                b.penalize(exc.wait if exc.wait is not None else 60.0)
                if attempt == 1:
                    raise
        raise AssertionError("unreachable")


async def complete_json(settings: Settings, system: str, user: str, *, max_tokens: int = 6000) -> tuple[dict, str]:
    """Return (parsed JSON, provider/model used). Raises NoModelAvailable, flagged as rate-limited
    and/or invalid-output when those were the causes, so callers can retry in the background."""
    errors: list[str] = []
    rate_limited = invalid = False
    async with httpx.AsyncClient(timeout=180) as client:
        for p in providers(settings):
            try:
                if bucket(p) is not None:
                    data = await _groq_call(client, p, system, user, max_tokens)
                else:
                    data = await _call(client, p, system, user, max_tokens)
                return data, f"{p.name}:{p.model}"
            except _RateLimited as exc:
                rate_limited = True
                log.warning("model provider %s rate limited: %s", p.name, exc)
                errors.append(f"{p.name}: {str(exc)[:160]}")
            except _InvalidOutput as exc:
                invalid = True
                log.warning("model provider %s (%s) returned invalid JSON: %s", p.name, p.model, exc)
                errors.append(f"{p.name}: invalid JSON: {str(exc)[:140]}")
            except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
                log.warning("model provider %s failed: %s", p.name, exc)
                errors.append(f"{p.name}: {str(exc)[:160]}")
    raise NoModelAvailable(
        "; ".join(errors) or "no model provider configured", rate_limited=rate_limited, invalid_output=invalid
    )
