"""The platform's AI client: OpenRouter (the only AI provider) through its OpenAI-compatible Responses API, using
the `openai` Python SDK purely as the HTTP client. Used by the website chatbot (services/chat/ai.py) and AI calling
agents (services/voice/ai.py); AI Team wraps it in services/ai_team/llm.py (tool calling and metering).

Requests are stateless (`store=False`). Long prompt prefixes are cached by the provider, so callers put the stable
instructions first and pass a `prompt_cache_key` that groups requests sharing that prefix."""
from typing import Any

from app.core.config import settings


def configured() -> bool:
    return bool(settings.OPENROUTER_API_KEY)


def client(*, timeout: float, max_retries: int):
    import openai

    return openai.OpenAI(api_key=settings.OPENROUTER_API_KEY, base_url=settings.AI_BASE_URL, timeout=timeout,
                         max_retries=max_retries)


def async_client(*, timeout: float, max_retries: int):
    import openai

    return openai.AsyncOpenAI(api_key=settings.OPENROUTER_API_KEY, base_url=settings.AI_BASE_URL, timeout=timeout,
                              max_retries=max_retries)


def reasoning(effort: str | None) -> dict:
    """`reasoning.effort` for the request, or nothing when the effort setting is empty (non-reasoning models)."""
    return {"reasoning": {"effort": effort}} if effort else {}


def _get(obj: Any, name: str, default: Any = None) -> Any:
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def refused(response: Any) -> bool:
    """True when the model declined: a `refusal` content part in any output message."""
    for item in _get(response, "output", None) or []:
        for part in _get(item, "content", None) or []:
            if _get(part, "type") == "refusal":
                return True
    return False


def stop_reason(response: Any) -> str:
    """"end_turn" for a complete answer, else the reason it stopped early (e.g. "max_output_tokens")."""
    if response is None:
        return "end_turn"
    details = _get(response, "incomplete_details", None)
    return (_get(details, "reason") or "incomplete") if _get(response, "status") == "incomplete" else "end_turn"


def usage(response: Any) -> dict | None:
    u = _get(response, "usage", None) if response is not None else None
    if u is None:
        return None
    details = _get(u, "input_tokens_details", None)
    return {"input": _get(u, "input_tokens"), "output": _get(u, "output_tokens"),
            "cache_read": _get(details, "cached_tokens") if details is not None else None}


# ------------------------------------------------------------------ the platform's OpenRouter account

# Shown to customers when the platform's own AI account is the problem (not their wallet or their request).
ACCOUNT_MESSAGE = "Lead Orbit's AI is paused for a short while. Our team has been told; please try again later."


def status_of(exc: BaseException) -> int | None:
    """The HTTP status of an openai SDK or httpx error, if it has one."""
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    return code if isinstance(code, int) else None


def report_account_problem(exc: BaseException) -> bool:
    """401 (the key is wrong, expired or revoked) or 402 (no credits) means the platform's OpenRouter account needs
    attention, and every AI feature fails until it gets it. Emails the platform admins (throttled by ops alerts).
    True when it was one of those."""
    code = status_of(exc)
    if code not in (401, 402):
        return False
    from app.services.ops import alerts

    if code == 402:
        alerts.alert("openrouter_credits", "OpenRouter is out of credits",
                     "OpenRouter answered 402 Payment Required: the account behind OPENROUTER_API_KEY has no credits. "
                     "Every AI feature (assistant, agents, chatbots, AI calls, meeting notes) fails until it's topped "
                     "up at openrouter.ai/settings/credits. Turning on auto top-up there prevents this.")
    else:
        alerts.alert("openrouter_key", "OpenRouter rejected the API key",
                     "OpenRouter answered 401: OPENROUTER_API_KEY is wrong, expired or revoked. Put a working key in "
                     ".env.production and recreate the backend, worker and scheduler containers.")
    return True
