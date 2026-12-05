"""Shared Groq API client, cached model selection, and retry-enabled completions."""

from __future__ import annotations

import os
import time
from typing import Any

from groq import Groq

_DEFAULT_API_KEY = ""
_MODEL_BLACKLIST = ("safeguard", "guard", "whisper", "tts", "embed")


class InvalidGroqKeyError(Exception):
    """Raised when Groq rejects the configured API key (e.g. HTTP 401) or none is set."""


def is_invalid_groq_key_error(exc: BaseException) -> bool:
    """Return True if an exception indicates a missing, malformed, or unauthorized Groq API key."""
    if isinstance(exc, InvalidGroqKeyError):
        return True
    if type(exc).__name__ == "AuthenticationError":
        return True
    if getattr(exc, "status_code", None) == 401:
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "invalid api key",
            "invalid_api_key",
            "incorrect api key",
            "authenticationerror",
            "groq api key is not configured",
        )
    ) or ("401" in msg and ("api key" in msg or "unauthorized" in msg or "auth" in msg))
_MODEL_PREFERENCES = (
    "gpt-oss-120b",
    "70b",
    "llama-3.3",
    "qwen",
    "32b",
    "120b",
    "gpt-oss-20b",
    "llama",
    "gpt",
)

_current_api_key: str = os.environ.get("GROQ_API_KEY", "").strip() or _DEFAULT_API_KEY
_preferred_model: str = os.environ.get("BOT_GROQ_MODEL", "auto").strip() or "auto"
_cached_models: dict[str, str] = {}

client = Groq(api_key=_current_api_key) if _current_api_key else None


def configure_client(api_key: str | None = None, model_name: str | None = None) -> Groq:
    """Configure or update the shared Groq client and optional model override."""
    global _current_api_key, _preferred_model, client

    if api_key is not None and api_key.strip():
        new_key = api_key.strip()
        if new_key != _current_api_key or client is None:
            _current_api_key = new_key
            client = Groq(api_key=_current_api_key)

    if model_name is not None:
        cleaned = model_name.strip()
        _preferred_model = cleaned if cleaned else "auto"

    if client is None:
        if not _current_api_key:
            raise InvalidGroqKeyError("Groq API key is not configured.")
        client = Groq(api_key=_current_api_key)

    return client


def get_client() -> Groq:
    """Return the active Groq client, initializing from env/default if needed."""
    return configure_client()


def get_best_model(force_refresh: bool = False) -> str:
    """Return the configured model or cache the best available Groq chat model."""
    if _preferred_model and _preferred_model.lower() != "auto":
        return _preferred_model

    active_client = get_client()
    if not force_refresh and _current_api_key in _cached_models:
        return _cached_models[_current_api_key]

    try:
        model_data = active_client.models.list().data
    except Exception as exc:
        if is_invalid_groq_key_error(exc):
            raise InvalidGroqKeyError(
                "Groq rejected your API key (401 Invalid API Key). Update it in the Account tab."
            ) from exc
        raise

    models = [
        m.id
        for m in model_data
        if not any(bad in m.id.lower() for bad in _MODEL_BLACKLIST)
    ]
    if not models:
        raise RuntimeError("No usable Groq models returned for this API key.")

    chosen = models[0]
    for pref in _MODEL_PREFERENCES:
        match = next((m for m in models if pref in m.lower()), None)
        if match is not None:
            chosen = match
            break

    _cached_models[_current_api_key] = chosen
    return chosen


def chat_completion(
    messages: list[dict[str, str]],
    model: str | None = None,
    temperature: float = 0,
    max_completion_tokens: int | None = None,
    top_p: float = 1,
    stream: bool = False,
    max_retries: int = 4,
) -> Any:
    """Call Groq chat completions with retry/backoff for rate limits and transient errors."""
    active_client = get_client()
    target_model = model or get_best_model()

    kwargs: dict[str, Any] = {
        "model": target_model,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
        "stream": stream,
    }
    if max_completion_tokens is not None:
        kwargs["max_completion_tokens"] = max_completion_tokens

    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            return active_client.chat.completions.create(**kwargs)
        except Exception as exc:
            if is_invalid_groq_key_error(exc):
                raise InvalidGroqKeyError(
                    "Groq rejected your API key (401 Invalid API Key). Update it in the Account tab."
                ) from exc
            last_exc = exc
            msg = str(exc).lower()
            is_retryable = any(
                token in msg
                for token in ("429", "rate limit", "rate_limit", "timeout", "temporarily", "502", "503")
            )
            if not is_retryable or attempt >= max_retries - 1:
                raise
            delay = min(16.0, 1.5 * (2**attempt))
            print(f"⏳ Groq API busy ({exc}). Retrying in {delay:.1f}s...")
            time.sleep(delay)

    raise last_exc  # pragma: no cover


def generate_code(description, top, down, solution, language):
    """Generate standalone or partial solution code via the shared Groq client."""
    completion = chat_completion(
        messages=[
            {
                "role": "system",
                "content": (
                    "Return **only** valid, complete runnable code for the problem (or the full modified starter code if existing starter code is provided). Always include necessary imports and main class/method if no Top/Bottom boilerplate is given. "
                    "Do NOT include explanations, comments, or unnecessary formatting. "
                    "If Top section and Bottom section are empty, you MUST return the ENTIRE standalone runnable program (for Java, always use: import java.util.*; public class Hello { public static void main(String[] args) { ... } } modifying any starter code in Solution section if present). Only return partial/missing lines if Top section or Bottom section is non-empty. "
                    "Do NOT wrap the response in triple quotes, brackets, or special characters. "
                    "The response should contain **only the required missing lines** as they should appear in the program."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Programming Language: {language}\n"
                    f"Description section: {description}\n"
                    f"Top section: {top}\n"
                    f"Bottom section: {down}\n"
                    f"Solution section: {solution}\n"
                    "Output raw code only with NO markdown backticks. If Top and Bottom are empty, output the COMPLETE runnable file (including imports and public class Hello for Java)."
                ),
            },
        ],
        temperature=0,
        max_completion_tokens=2024,
        top_p=1,
        stream=True,
    )

    ai_solution = ""
    for chunk in completion:
        ai_solution += chunk.choices[0].delta.content or ""

    preserve_indent = "python" in str(language or "").lower()
    lines = [
        (line.expandtabs(4).rstrip() if preserve_indent else line.lstrip())
        for line in ai_solution.splitlines()
        if not line.strip().startswith("```")
    ]
    return "\n".join(lines)

