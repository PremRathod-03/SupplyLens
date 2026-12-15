"""Free-plan-gated Groq structured-output provider; no hidden tools or retries."""
import json
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.config import Settings
from app.grounded_generation.schemas import DraftAnswer, ProviderUsage

ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "openai/gpt-oss-20b"
MAX_OUTPUT_TOKENS = 1000
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["COMPLETE", "PARTIAL"]},
        "findings": {"type": "array", "items": {"$ref": "#/$defs/finding"}},
        "recommendations": {"type": "array", "items": {"$ref": "#/$defs/finding"}},
        "limitations": {"type": "array", "items": {"type": "string"}},
        "missing_evidence": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status", "findings", "recommendations", "limitations", "missing_evidence"],
    "$defs": {"finding": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "text": {"type": "string"},
            "evidence_ids": {"type": "array", "items": {"type": "string"}},
            "support_excerpt": {"type": "string"},
        },
        "required": ["text", "evidence_ids", "support_excerpt"],
    }},
}


class ProviderError(Exception):
    """Sanitized provider failure; never contains response body or credentials."""


class ProviderUnavailable(ProviderError):
    pass


class ProviderRateLimited(ProviderError):
    pass


class ProviderTimedOut(ProviderError):
    pass


class ProviderMalformed(ProviderError):
    pass


@dataclass
class Generation:
    draft: DraftAnswer
    usage: ProviderUsage


class GenerationProvider(Protocol):
    def generate(self, system: str, user: str, timeout_seconds: float) -> Generation: ...


def availability(settings: Settings) -> tuple[bool, str]:
    if settings.llm_provider != "groq_free":
        return False, "Set LLM_PROVIDER=groq_free for the explicitly gated free-plan provider."
    if not settings.groq_free_tier_confirmed:
        return False, "Confirm the account is on Groq Free, then set GROQ_FREE_TIER_CONFIRMED=true."
    if settings.groq_model != MODEL:
        return False, f"Only verified model {MODEL} is enabled for this local implementation."
    if settings.groq_api_key is None or not settings.groq_api_key.get_secret_value():
        return False, "Set GROQ_API_KEY in the local ignored .env file."
    return True, "Groq Free configuration is present; live account status still requires verification."


class GroqFreeProvider:
    def __init__(self, settings: Settings):
        ok, reason = availability(settings)
        if not ok:
            raise ProviderUnavailable(reason)
        assert settings.groq_api_key is not None
        self._key = settings.groq_api_key.get_secret_value()
        self.model = settings.groq_model

    def generate(self, system: str, user: str, timeout_seconds: float) -> Generation:
        if timeout_seconds <= 0:
            raise ProviderTimedOut("Overall request deadline exhausted.")
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "supplylens_answer", "strict": True, "schema": SCHEMA}},
            "temperature": 0,
            "max_completion_tokens": MAX_OUTPUT_TOKENS,
            "reasoning_effort": "low",
        }
        request = Request(ENDPOINT, data=json.dumps(body).encode(), method="POST", headers={
            "Authorization": f"Bearer {self._key}", "Content-Type": "application/json",
            "Accept": "application/json", "User-Agent": "SupplyLensAI/0.1"})
        started = perf_counter()
        try:
            with urlopen(request, timeout=max(0.1, min(timeout_seconds, 20))) as response:
                payload = json.loads(response.read(512_000))
        except HTTPError as exc:
            if exc.code == 429:
                raise ProviderRateLimited("Free-plan rate limit reached.") from None
            if exc.code in {401, 403}:
                raise ProviderUnavailable("Provider credential or account access was rejected.") from None
            raise ProviderError(f"Provider request failed (HTTP {exc.code}).") from None
        except (TimeoutError, URLError):
            raise ProviderTimedOut("Provider request timed out or could not connect.") from None
        except (ValueError, UnicodeError):
            raise ProviderMalformed("Provider returned malformed JSON.") from None
        try:
            content = payload["choices"][0]["message"]["content"]
            draft = DraftAnswer.model_validate_json(content)
            usage = payload.get("usage", {})
            return Generation(draft=draft, usage=ProviderUsage(
                provider="groq_free", model=self.model, calls=1,
                input_tokens=int(usage.get("prompt_tokens", 0)),
                output_tokens=int(usage.get("completion_tokens", 0)),
                latency_ms=round((perf_counter() - started) * 1000, 3)))
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderMalformed("Provider response did not match the answer schema.") from None
