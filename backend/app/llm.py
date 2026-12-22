"""Thin wrapper around the Claude API. Without a key, `available()` is False and callers use rule-based output."""
import json
import logging
from typing import Any, Awaitable, Callable, TypeVar
import anthropic
from pydantic import BaseModel, ValidationError
from .config import settings

log = logging.getLogger("atlas.llm")
T = TypeVar("T", bound=BaseModel)
_client: anthropic.AsyncAnthropic | None = None
usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "last_error": None}


class LLMError(Exception):
    pass


def available() -> bool:
    return bool(settings().anthropic_api_key)


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings().anthropic_api_key, max_retries=3, timeout=300)
    return _client


async def _create(**kw) -> Any:
    try:
        # Streaming under the hood avoids HTTP timeouts on long answers.
        async with client().messages.stream(**kw) as st:
            r = await st.get_final_message()
    except anthropic.AuthenticationError:
        usage["last_error"] = "The Anthropic API key was rejected."
        raise LLMError(usage["last_error"])
    except anthropic.RateLimitError:
        usage["last_error"] = "The Anthropic API rate limit was reached. Try again in a minute."
        raise LLMError(usage["last_error"])
    except anthropic.APIStatusError as e:
        usage["last_error"] = f"The AI model returned an error (HTTP {e.status_code})."
        log.error("anthropic: %s", e)
        raise LLMError(usage["last_error"])
    except anthropic.APIError as e:
        usage["last_error"] = "The AI model could not be reached."
        log.error("anthropic: %s", e)
        raise LLMError(usage["last_error"])
    usage["calls"] += 1
    usage["input_tokens"] += r.usage.input_tokens
    usage["output_tokens"] += r.usage.output_tokens
    if r.stop_reason == "refusal":
        raise LLMError("The AI model declined this request.")
    return r


def _text(r) -> str:
    return "".join(b.text for b in r.content if b.type == "text").strip()


def _strict(schema: dict) -> dict:
    """Structured outputs need every object closed and every key required."""
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            schema["additionalProperties"] = False
            schema["required"] = list(schema.get("properties", {}))
        for k in ("default", "title") if "type" in schema or "$ref" in schema or "anyOf" in schema else ():
            if not isinstance(schema.get(k), dict):
                schema.pop(k, None)
        for v in schema.values():
            for x in v if isinstance(v, list) else [v]:
                if isinstance(x, dict):
                    _strict(x)
    return schema


async def structured(system: str, prompt: str, model_cls: type[T], *, max_tokens: int = 16000, effort: str = "medium", fast: bool = False) -> T:
    """JSON validated against a schema. The API's schema match is treated as likely, not certain, so we validate and retry once."""
    msgs = [{"role": "user", "content": prompt}]
    kw: dict = {"output_config": {"format": {"type": "json_schema", "schema": _strict(model_cls.model_json_schema())}}}
    if not fast:
        kw["output_config"]["effort"] = effort
    for attempt in range(2):
        r = await _create(model=settings().atlas_llm_fast_model if fast else settings().atlas_llm_model, max_tokens=max_tokens, system=system, messages=msgs, **kw)
        t = _text(r)
        try:
            return model_cls.model_validate_json(t)
        except ValidationError as e:
            log.warning("structured output did not validate (attempt %d, stop=%s)", attempt + 1, r.stop_reason)
            if attempt == 0:
                msgs = [{"role": "user", "content": f"{prompt}\n\nYour previous reply did not match the required JSON schema: {str(e)[:600]}\nReturn only valid JSON."}]
    raise LLMError("The AI model's answer was not in the expected format.")


async def tool_loop(system: str, prompt: str, tools: list[dict], run: Callable[[str, dict], Awaitable[str]], *, rounds: int = 4, effort: str = "medium") -> str:
    """Let the model call research tools until it has what it needs. Returns its closing note."""
    import asyncio
    msgs: list[dict] = [{"role": "user", "content": prompt}]
    for i in range(rounds + 1):
        extra = {"tool_choice": {"type": "none"}} if i == rounds else {}
        r = await _create(model=settings().atlas_llm_model, max_tokens=8000, system=system, tools=tools, messages=msgs, output_config={"effort": effort}, **extra)
        calls = [b for b in r.content if b.type == "tool_use"]
        if not calls or r.stop_reason != "tool_use":
            return _text(r)
        # Thinking blocks must be passed back untouched, so the whole content goes back as it came.
        msgs.append({"role": "assistant", "content": r.content})
        res = await asyncio.gather(*[run(c.name, c.input if isinstance(c.input, dict) else json.loads(c.input)) for c in calls])
        msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": c.id, "content": t} for c, t in zip(calls, res)]})
    return ""
