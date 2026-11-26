"""
Sanatan Drishti - the one place a chat model is built.

Two layers live here. The first half is the original Gemini path, with
the fallback chain described below. The second half (from "PROVIDER-
AGNOSTIC LAYER") builds a model from whichever integration the control
panel has activated - Gemini, OpenAI, Anthropic, or any OpenAI-compatible
endpoint including one on your own hardware.

Call invoke_active() rather than invoke() for anything new: it honours
the operator's choice, while invoke() is hard-wired to Gemini.

Why this file has fallback logic
--------------------------------
Google returns 503 UNAVAILABLE ("this model is currently experiencing
high demand") on popular models at busy times. LangChain's own retry
then backs off silently, so a web request appears to hang for a minute
and the customer sees a spinner that never stops.

So: try the preferred model, and on a TRANSIENT error move straight to
the next model in the chain instead of waiting. If the whole chain is
busy, wait a couple of seconds and walk it once more - a 503 spike is
usually seconds long, and a second pass costs less than making the
customer resubmit the form.

Three kinds of failure, three different responses:

    transient   503, 429, timeouts        -> next model, then retry pass
    missing     model name does not exist -> skip it, try the next one
    permanent   bad key, billing, quota   -> stop at once, nothing will help

The "missing" case matters. An unknown model name used to be treated as
permanent, which aborted the entire chain - so one stale name in
GEMINI_FALLBACK_MODELS could take down report generation even though
the models after it were healthy.
"""

from __future__ import annotations

import logging
import re
import time
from functools import lru_cache
from typing import Any, List, Sequence

import config


# Imported defensively, not at the top as a hard requirement.
#
# The agent is provider-agnostic, so an operator who runs it on OpenAI
# or on their own model has no reason to install the Google package. If
# this were a plain top-level import, that operator's server would fail
# to start at all - a missing optional adapter taking down the entire
# site, including the pages that need no model whatsoever.
try:
    from langchain_google_genai import ChatGoogleGenerativeAI
    GEMINI_ADAPTER = True
except Exception:                                    # pragma: no cover
    ChatGoogleGenerativeAI = None                    # type: ignore
    GEMINI_ADAPTER = False


logger = logging.getLogger("sanatan_drishti.llm")

# Indirection so tests can run the retry logic without really sleeping.
_sleep = time.sleep
_clock = time.monotonic


class ModelUnavailable(RuntimeError):
    """Every model in the chain was busy or failed transiently."""


class InvalidModelOutput(ModelUnavailable):
    """
    Models answered, but no answer passed the caller's validator (cut off by
    the token limit, empty, blocked, sections missing...). `best` is the least
    bad reply as (response, model_name, check) so the caller may still use a
    clean partial; None if nothing usable came back.
    """

    def __init__(self, message: str, best=None, problems=None):
        super().__init__(message)
        self.best = best
        self.problems = list(problems or [])


class ModelMisconfigured(RuntimeError):
    """A permanent problem: bad key, billing, quota exhausted."""


# Busy - try something else, and try again shortly.
TRANSIENT_MARKERS = (
    "503",
    "unavailable",
    "overloaded",
    "high demand",
    "429",
    "rate limit",
    "resource has been exhausted",
    "resourceexhausted",
    "deadline exceeded",
    "timeout",
    "internal error",
    "500",
)

# This particular model name is wrong or retired. Other models are fine.
MISSING_MARKERS = (
    "is not found",
    "not found for api version",
    "404",
    "was not found",
    "is not supported",
    "does not exist",
)

# Nothing we try will work until a human changes something.
PERMANENT_MARKERS = (
    "api key not valid",
    "api_key_invalid",
    "permission denied",
    "permission_denied",
    "403",
    "401",
    "unregistered callers",
    "billing",
    "quota exceeded for quota metric",
)


# Google's "429 RESOURCE_EXHAUSTED" covers two very different things. A per-minute
# limit (the free tier allows 5 requests a minute per model) clears by itself in
# seconds and the error even says how long to wait ("Please retry in 46.2s"). A
# per-day limit does not clear today. The message for both also mentions "billing"
# ("check your plan and billing details"), which used to make a per-minute limit look
# permanent and stopped the whole chain (live logs, 17 Nov 2026).
_RATE_WORDS = ("perminute", "per minute", "requests per minute", "retry in", "retrydelay", "rate limit")
_DAY_WORDS = ("perday", "per day", "requests per day", "daily")
_RETRY_IN = re.compile(r"retry in ([0-9]+(?:\.[0-9]+)?)\s*s", re.I)
_RETRY_DELAY = re.compile(r"retrydelay['\"]?\s*[:=]\s*['\"]?([0-9]+(?:\.[0-9]+)?)s", re.I)


def retry_after(error: Exception) -> float | None:
    """The wait the provider asked for, in seconds, if the error says (None if not)."""
    text = str(error)
    for pattern in (_RETRY_IN, _RETRY_DELAY):
        match = pattern.search(text)
        if match:
            try:
                return max(0.0, float(match.group(1)))
            except ValueError:
                return None
    return None


def _classify(error: Exception) -> str:
    """transient | rate_limited | quota_day | missing | permanent | unknown"""
    text = f"{type(error).__name__} {error}".lower()
    squashed = text.replace(" ", "")

    if "429" in text or "resource_exhausted" in squashed or "resourceexhausted" in squashed:
        if any(word.replace(" ", "") in squashed for word in _DAY_WORDS) and not any(
                word.replace(" ", "") in squashed for word in ("perminute",)):
            return "quota_day"
        if any(word.replace(" ", "") in squashed for word in _RATE_WORDS) or "quota" not in text:
            return "rate_limited"

    # Order matters: a permanent problem often also mentions a code that
    # appears in the other lists.
    for marker in PERMANENT_MARKERS:
        if marker in text:
            return "permanent"

    for marker in MISSING_MARKERS:
        if marker in text:
            return "missing"

    for marker in TRANSIENT_MARKERS:
        if marker in text:
            return "transient"

    return "unknown"


@lru_cache(maxsize=16)
def get_llm(
    model: str | None = None,
    temperature: float | None = None,
    api_key: str | None = None,
    max_output_tokens: int | None = None,
) -> ChatGoogleGenerativeAI:
    """
    Build (and cache) a Gemini chat client for ONE model.

    `api_key` exists so a future per-customer key can be passed in
    without touching call sites. None means the server key.
    """

    if not GEMINI_ADAPTER:
        raise ModelMisconfigured(
            "The langchain-google-genai package is not installed. "
            "Run: pip install langchain-google-genai"
        )

    return ChatGoogleGenerativeAI(
        model=model or config.GEMINI_MODEL,
        temperature=(
            config.GEMINI_TEMPERATURE if temperature is None else temperature
        ),
        # We do our own fallback, so keep per-model retrying short -
        # otherwise a busy model eats a minute before we ever try the
        # next one.
        max_retries=1,
        timeout=config.GEMINI_TIMEOUT_SECONDS,
        max_output_tokens=max_output_tokens or config.LLM_MAX_OUTPUT_TOKENS,
        google_api_key=api_key or config.require_gemini_key(),
    )


def model_chain(preferred: str | None = None) -> List[str]:
    """The preferred model first, then the configured fallbacks."""

    chain = [preferred or config.GEMINI_MODEL]

    for name in config.GEMINI_FALLBACK_MODELS:
        if name and name not in chain:
            chain.append(name)

    return chain


def _one_pass(
    chain: Sequence[str],
    messages: Sequence[Any],
    api_key: str | None,
    problems: List[str],
    dead: set,
) -> tuple[Any, str] | None:
    """
    Walk the chain once. Returns (response, model) or None if every
    model that is still worth trying failed transiently.

    Models that turn out not to exist are added to `dead` so the retry
    pass does not waste time on them again.
    """

    for name in chain:

        if name in dead:
            continue

        try:
            response = get_llm(model=name, api_key=api_key).invoke(messages)
            return response, name

        except Exception as error:

            kind = _classify(error)
            summary = f"{name}: {type(error).__name__}: {str(error)[:180]}"

            logger.warning("model %s failed (%s) - %s", name, kind, error)

            if kind == "permanent":
                raise ModelMisconfigured(summary) from error

            if kind in ("missing", "quota_day"):
                # Wrong name, or no quota left today: never try it again this run.
                dead.add(name)

            problems.append(summary)

    return None


def invoke(
    messages: Sequence[Any],
    model: str | None = None,
    api_key: str | None = None,
) -> tuple[Any, str]:
    """
    Send `messages` to the first model in the chain that answers.

    Returns (response, model_name_that_answered).

    Raises ModelMisconfigured for a permanent problem, or
    ModelUnavailable if every model was busy on both passes.
    """

    chain = model_chain(model)
    problems: List[str] = []
    dead: set = set()

    for attempt in range(2):

        if attempt:
            # A 503 spike is usually seconds long. One short wait is
            # worth it; more than that and the customer is better served
            # by the calculated chart while they retry.
            _sleep(2.0)
            logger.warning("whole chain busy - second pass")

        result = _one_pass(chain, messages, api_key, problems, dead)

        if result is not None:
            response, name = result
            if name != chain[0] or attempt:
                logger.warning("answered by %s on pass %d", name, attempt + 1)
            return response, name

        if len(dead) == len(chain):
            # Nothing left that exists - retrying is pointless.
            raise ModelMisconfigured(
                "No configured Gemini model name exists. Check GEMINI_MODEL "
                "and GEMINI_FALLBACK_MODELS in .env. " + " | ".join(problems)
            )

    raise ModelUnavailable(
        "Every Gemini model in the chain is busy right now. "
        + " | ".join(problems)
    )


# ======================================================================
# PROVIDER-AGNOSTIC LAYER
# ======================================================================
#
# Everything above is the Gemini chain, and it stays: it is the tuned
# path the reports run on. What follows lets the agent run on whatever
# the admin panel points it at instead - OpenAI, Anthropic, a local
# llama, your own gateway - without any call site knowing which.
#
# The adapters are imported inside the functions on purpose. A host that
# never installs langchain-openai should not fail to boot because of an
# import for a provider nobody configured.


def _float(value: str, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def build_chat_model(
    resolved,
    model_name: str | None = None,
    api_key: str | None = None,
    max_output_tokens: int | None = None,
    timeout: float | None = None,
    thinking_level: str | None = None,
    temperature: float | None = None,
):
    """
    Turn one resolved integration into a LangChain chat model.

    `resolved` is an integrations.Resolved. `api_key`, when given,
    overrides the key stored on the integration - this is how a
    business customer's own key (Principal.api_key, for a caller who
    supplied their own credentials) is used instead of the server's.
    Raises ModelMisconfigured with a sentence a non-programmer can act
    on, because this error surfaces in the admin panel.
    """

    kind = resolved.type

    # A caller-set temperature (the AI Astrologer's own setting) wins over the integration's.
    temperature = (float(temperature) if temperature is not None
                   else _float(resolved.get("temperature", "0.4"), 0.4))

    # Always set an explicit output ceiling and a timeout: never rely on a
    # provider's own default (see config.LLM_MAX_OUTPUT_TOKENS).
    max_tokens = int(max_output_tokens or config.LLM_MAX_OUTPUT_TOKENS)
    seconds = float(timeout or config.GEMINI_TIMEOUT_SECONDS)

    if kind == "google_gemini":

        if not GEMINI_ADAPTER:
            raise ModelMisconfigured(
                "This provider needs the langchain-google-genai package. "
                "Run: pip install langchain-google-genai"
            )

        resolved_key = api_key or resolved.get("api_key")

        if not resolved_key:
            raise ModelMisconfigured("No Gemini API key is configured.")

        gemini_kwargs = dict(
            model=model_name or resolved.get("model", config.GEMINI_MODEL),
            temperature=temperature,
            max_retries=1,
            timeout=seconds,
            max_output_tokens=max_tokens,
            google_api_key=resolved_key,
        )

        # Optional speed-up (GEMINI_THINKING_LEVEL): less "thinking" before the
        # answer on Gemini 3.x. If this adapter version does not accept the
        # setting, carry on without it rather than failing the request.
        level = thinking_level or config.GEMINI_THINKING_LEVEL
        if level and str(gemini_kwargs["model"]).startswith("gemini-3"):
            try:
                return ChatGoogleGenerativeAI(thinking_level=level, **gemini_kwargs)
            except Exception:
                logger.warning("thinking_level=%s not accepted by this adapter; ignored", level)

        return ChatGoogleGenerativeAI(**gemini_kwargs)

    if kind in ("openai", "openai_compatible"):

        try:
            from langchain_openai import ChatOpenAI
        except Exception as error:
            raise ModelMisconfigured(
                "This provider needs the langchain-openai package. "
                "Run: pip install langchain-openai"
            ) from error

        kwargs: dict = {
            "model": model_name or resolved.get("model"),
            "temperature": temperature,
            "max_retries": 1,
            "timeout": seconds,
            "max_tokens": max_tokens,
        }

        base_url = resolved.get("base_url")

        if base_url:
            import netguard
            netguard.check_url(base_url, resolve=True)    # raises UnsafeURL (a ValueError)
            kwargs["base_url"] = base_url.rstrip("/")

        # A local server (Ollama, vLLM) usually wants no key at all, but
        # the client insists on a string. "not-needed" is the convention.
        kwargs["api_key"] = api_key or resolved.get("api_key") or "not-needed"

        return ChatOpenAI(**kwargs)

    if kind == "anthropic":

        try:
            from langchain_anthropic import ChatAnthropic
        except Exception as error:
            raise ModelMisconfigured(
                "This provider needs the langchain-anthropic package. "
                "Run: pip install langchain-anthropic"
            ) from error

        resolved_key = api_key or resolved.get("api_key")

        if not resolved_key:
            raise ModelMisconfigured("No Anthropic API key is configured.")

        return ChatAnthropic(
            model=model_name or resolved.get("model"),
            temperature=temperature,
            timeout=seconds,
            max_retries=1,
            max_tokens=max_tokens,
            api_key=resolved_key,
        )

    raise ModelMisconfigured(
        f"'{kind}' is not a model provider this build knows how to call."
    )


def active_model():
    """
    The chat model the agent should use, or None when nothing at all is
    configured. Never raises - a missing provider is a state the site
    has to be able to report rather than crash on.
    """

    import integrations

    chosen = integrations.active_llm()

    if not chosen:
        return None

    try:
        return build_chat_model(chosen)
    except Exception as error:
        logger.error("active model could not be built: %s", error)
        return None


def active_chain(resolved) -> List[str]:
    """The model names to try for this provider, best first."""

    primary = resolved.get("model") or config.GEMINI_MODEL

    chain = [primary]

    for name in (resolved.get("fallback_models", "") or "").split(","):
        name = name.strip()
        if name and name not in chain:
            chain.append(name)

    return chain


def is_configured() -> bool:
    """True when some model provider can answer (any provider, not only Gemini)."""

    try:
        import integrations
        return integrations.active_llm() is not None
    except Exception:
        return config.gemini_is_configured()


# Google rejects a request deadline shorter than this (HTTP 400 INVALID_ARGUMENT).
MIN_ATTEMPT_SECONDS = 10.0


def backoff_seconds(attempt: int, asked: float = 0.0) -> float:
    """Wait before pass `attempt` (1 = the second pass): 2, 4, 8 ... seconds, or what a
    rate-limited provider asked for (capped at LLM_MAX_BACKOFF_SECONDS), whichever is longer."""
    base = config.LLM_BACKOFF_SECONDS * (2 ** max(0, attempt - 1))
    return float(min(max(base, asked or 0.0), config.LLM_MAX_BACKOFF_SECONDS))


def invoke_active(
    messages: Sequence[Any],
    tools: Sequence[Any] | None = None,
    api_key: str | None = None,
    validator=None,
    max_output_tokens: int | None = None,
    deadline_seconds: float | None = None,
    attempt_timeout: float | None = None,
    thinking_level: str | None = None,
    temperature: float | None = None,
    prefer: Sequence[str] | None = None,
) -> tuple[Any, str]:
    """
    Send `messages` to whichever provider is active, walking that
    provider's fallback chain the same way the Gemini path does.

    `tools`, when given, is bound to each candidate model before it is
    invoked - so the conversational agent keeps its tools (the birth
    chart calculator, any admin-configured endpoint) no matter which
    model in the chain ends up answering. A model that cannot bind
    tools at all falls back to answering without them rather than
    failing the whole turn.

    `api_key`, when given, overrides the configured integration's own
    key for every model in the chain - this is how a business caller's
    own key (report_service.generate_report's `api_key` argument) gets
    used instead of the server's.

    `validator(response)` (Stage 2) judges a reply that arrived. It returns an
    object with `.ok`, `.problems`, `.usable_partial` (see llm_guard.Check).
    A reply that is not ok is treated like a failed attempt: the next model is
    tried. If none passes, InvalidModelOutput is raised carrying the best
    reply so the caller can still show a clean partial.

    `max_output_tokens` is the output ceiling (default config.LLM_MAX_OUTPUT_TOKENS).
    `deadline_seconds` is the wall-clock budget for the whole call across all
    models and passes (default config.LLM_TOTAL_DEADLINE_SECONDS); each attempt
    also gets no more than the time left, so one request can never hold a
    worker for models x passes x timeout. `attempt_timeout` is the ceiling for
    ONE attempt (default config.GEMINI_TIMEOUT_SECONDS); long generations such as
    a full report pass a larger one.

    An attempt is only started if at least MIN_ATTEMPT_SECONDS of budget remain:
    Google rejects a request whose deadline is under 10 s (HTTP 400), so a call
    with 5 s left could only fail (seen in the Stage 2 live test).

    `prefer` moves these models (only ones already in the provider's chain) to the
    front, in that order; the rest keep their order as fallbacks. The AI Astrologer's
    quick answers use it to start with the fastest model (see config.AI_QUICK_MODELS).

    Returns (response, model_name). Raises ModelMisconfigured, ModelUnavailable
    or InvalidModelOutput.
    """

    import integrations

    chosen = integrations.active_llm()

    if chosen is None:
        raise ModelMisconfigured(
            "No language model is configured. Add one in the admin "
            "panel under Integrations, or set GEMINI_API_KEY."
        )

    budget = float(deadline_seconds or config.LLM_TOTAL_DEADLINE_SECONDS)
    per_attempt = float(attempt_timeout or config.GEMINI_TIMEOUT_SECONDS)
    started = _clock()

    def remaining() -> float:
        return budget - (_clock() - started)

    chain = active_chain(chosen)
    if prefer:
        front = [n for n in prefer if n in chain]
        chain = front + [n for n in chain if n not in front]
    problems: List[str] = []
    dead: set = set()
    best = None            # (rank, response, model, check)
    out_of_time = False
    asked_wait = 0.0       # the longest wait a rate-limited model asked for on this pass

    for attempt in range(config.LLM_PASSES):

        if attempt:
            # Exponential backoff (2 s, 4 s, 8 s ...), or longer when the provider said how
            # long its per-minute limit needs - but never past the time budget.
            wait = backoff_seconds(attempt, asked_wait)
            if remaining() < MIN_ATTEMPT_SECONDS + wait:
                if asked_wait and remaining() >= MIN_ATTEMPT_SECONDS + backoff_seconds(attempt, 0.0):
                    wait = backoff_seconds(attempt, 0.0)        # cannot wait the full hint; try anyway
                else:
                    out_of_time = True
                    break
            _sleep(wait)
            logger.warning("whole chain busy or unusable - pass %d after %.1fs", attempt + 1, wait)
            asked_wait = 0.0

        for name in chain:

            if name in dead:
                continue

            if remaining() < MIN_ATTEMPT_SECONDS:
                out_of_time = True
                break

            try:
                extra = {"thinking_level": thinking_level} if thinking_level else {}
                if temperature is not None:
                    extra["temperature"] = temperature
                model = build_chat_model(
                    chosen, model_name=name, api_key=api_key,
                    max_output_tokens=max_output_tokens,
                    timeout=min(per_attempt, remaining()),
                    **extra,
                )

                if tools:
                    try:
                        model = model.bind_tools(tools)
                    except Exception as bind_error:
                        logger.warning(
                            "model %s does not support tool binding "
                            "(%s) - answering without tools",
                            name, bind_error,
                        )

                response = model.invoke(messages)

                if validator is None:
                    return response, name

                check = validator(response)

                if check.ok:
                    return response, name

                codes = ",".join(check.problems)
                logger.warning("model %s returned an unusable reply (%s)", name, codes)
                problems.append(f"{name}: unusable reply ({codes})")

                # keep the least bad reply: a clean partial beats anything else
                rank = (2 if getattr(check, "usable_partial", False) else 0) + (
                    1 if "empty" not in check.problems and "blocked" not in check.problems else 0)
                if best is None or rank > best[0]:
                    best = (rank, response, name, check)

            except ModelMisconfigured:
                raise

            except Exception as error:

                kind = _classify(error)
                summary = f"{name}: {type(error).__name__}: {str(error)[:180]}"

                logger.warning("model %s failed (%s) - %s", name, kind, error)

                if kind == "permanent":
                    raise ModelMisconfigured(summary) from error

                if kind in ("missing", "quota_day"):
                    dead.add(name)

                if kind == "rate_limited":
                    asked_wait = max(asked_wait, retry_after(error) or 0.0)

                problems.append(summary)

        if out_of_time:
            break

        if len(dead) == len(chain):
            raise ModelMisconfigured(
                f"No model configured for '{chosen.label}' can be used (name unknown or "
                "today's quota used up). "
                + " | ".join(problems)
            )

    if out_of_time:
        problems.append(f"time budget of {budget:.0f}s used up")

    if best is not None:
        raise InvalidModelOutput(
            f"No model produced a usable reply for '{chosen.label}'. "
            + " | ".join(problems),
            best=(best[1], best[2], best[3]),
            problems=problems,
        )

    raise ModelUnavailable(
        f"Every model configured for '{chosen.label}' is busy right now. "
        + " | ".join(problems)
    )


def describe_active() -> dict:
    """What /api/health and the admin panel say about the model."""

    import integrations

    try:
        chosen = integrations.active_llm()
    except Exception as error:
        return {"configured": False, "error": str(error)}

    if not chosen:
        return {
            "configured": False,
            "provider": None,
            "model": None,
            "detail": "No language model configured.",
        }

    return {
        "configured": True,
        "provider": chosen.key,
        "provider_type": chosen.type,
        "label": chosen.label,
        "model": chosen.get("model"),
        "source": chosen.source,
    }
