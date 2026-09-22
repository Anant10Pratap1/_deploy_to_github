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


class ModelUnavailable(RuntimeError):
    """Every model in the chain was busy or failed transiently."""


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


def _classify(error: Exception) -> str:
    text = f"{type(error).__name__} {error}".lower()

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

            if kind == "missing":
                # Wrong name in the chain. Never try it again this run.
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
            time.sleep(2.0)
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

    temperature = _float(resolved.get("temperature", "0.4"), 0.4)

    if kind == "google_gemini":

        if not GEMINI_ADAPTER:
            raise ModelMisconfigured(
                "This provider needs the langchain-google-genai package. "
                "Run: pip install langchain-google-genai"
            )

        resolved_key = api_key or resolved.get("api_key")

        if not resolved_key:
            raise ModelMisconfigured("No Gemini API key is configured.")

        return ChatGoogleGenerativeAI(
            model=model_name or resolved.get("model", config.GEMINI_MODEL),
            temperature=temperature,
            max_retries=1,
            timeout=config.GEMINI_TIMEOUT_SECONDS,
            google_api_key=resolved_key,
        )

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
            "timeout": config.GEMINI_TIMEOUT_SECONDS,
        }

        base_url = resolved.get("base_url")

        if base_url:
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
            timeout=config.GEMINI_TIMEOUT_SECONDS,
            max_retries=1,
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


def invoke_active(
    messages: Sequence[Any],
    tools: Sequence[Any] | None = None,
    api_key: str | None = None,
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

    Returns (response, model_name). Raises ModelMisconfigured or
    ModelUnavailable, exactly as invoke() does, so report_service needs
    no new error handling.
    """

    import integrations

    chosen = integrations.active_llm()

    if chosen is None:
        raise ModelMisconfigured(
            "No language model is configured. Add one in the admin "
            "panel under Integrations, or set GEMINI_API_KEY."
        )

    chain = active_chain(chosen)
    problems: List[str] = []
    dead: set = set()

    for attempt in range(2):

        if attempt:
            time.sleep(2.0)
            logger.warning("whole chain busy - second pass")

        for name in chain:

            if name in dead:
                continue

            try:
                model = build_chat_model(
                    chosen, model_name=name, api_key=api_key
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

                return model.invoke(messages), name

            except ModelMisconfigured:
                raise

            except Exception as error:

                kind = _classify(error)
                summary = f"{name}: {type(error).__name__}: {str(error)[:180]}"

                logger.warning("model %s failed (%s) - %s", name, kind, error)

                if kind == "permanent":
                    raise ModelMisconfigured(summary) from error

                if kind == "missing":
                    dead.add(name)

                problems.append(summary)

        if len(dead) == len(chain):
            raise ModelMisconfigured(
                f"No model name configured for '{chosen.label}' exists. "
                + " | ".join(problems)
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
