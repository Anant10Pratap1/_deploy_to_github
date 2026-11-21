"""
Sanatan Drishti - the AI Astrologer for signed-in members (/app#astrologer).

It is the same agent as /chat (agent_graph: the admin's model and prompt, the chart tools and
the RAG grounding), with an account-level allowance in front of it:

  free account   SD_FREE_AI_RESPONSES (10) answers for the life of the account  counter "ai_chat"
  Premium        SD_PREMIUM_AI_PER_DAY (50) answers a day, fair use             counter "ai_chat_premium"

The allowance lives in the same ledger as the reports (sd_feature_ledger) under its own counter,
so report credits and AI credits never mix. Each answer:

  1. reserves one place (sd_feature_reserve: a per-account advisory lock, and live reservations
     count against the limit, so parallel requests cannot go past it);
  2. asks the agent;
  3. commits the place only when a non-empty answer is delivered, and gives it back on any
     failure (model busy, timeout, empty reply, an exception).

Nothing the member writes is stored: the ledger row keeps only the model name and token counts
(for the admin's cost view). The conversation stays in the browser, as it does for /chat.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any, Dict, List, Optional

import config
import durable
import entitlements

logger = logging.getLogger("sanatan_drishti.astrologer")

FREE_AI_RESPONSES = config._env_number("SD_FREE_AI_RESPONSES", 10, int, 0, 1000)
PREMIUM_AI_PER_DAY = config._env_number("SD_PREMIUM_AI_PER_DAY", 50, int, 1, 10000)
REPORT_TYPE = "ai_astrologer"
FREE_COUNTER, PREMIUM_COUNTER = "ai_chat", "ai_chat_premium"


class AnswerFailed(Exception):
    """The agent did not produce an answer; nothing was spent."""

    def __init__(self, public: str):
        super().__init__(public)
        self.public = public


def _limit_message(premium: bool) -> str:
    if premium:
        return (f"You have used today's {PREMIUM_AI_PER_DAY} AI Astrologer answers. "
                "They renew tomorrow (India time).")
    return (f"You have used all {FREE_AI_RESPONSES} free AI Astrologer responses. "
            "Upgrade your plan to continue your conversation.")


def allowance(state: entitlements.State) -> Dict[str, Any]:
    """{"premium", "used", "limit", "remaining", "period"} for this account, from the ledger counts."""
    if state.premium:
        used = int(state.counts.get(PREMIUM_COUNTER, 0))
        limit, period = PREMIUM_AI_PER_DAY, "day"
    else:
        used = int(state.counts.get(FREE_COUNTER, 0))
        limit, period = FREE_AI_RESPONSES, "life"
    return {"premium": state.premium, "used": used, "limit": limit,
            "remaining": max(0, limit - used), "period": period}


def _context_line(birth: Optional[Dict[str, Any]]) -> str:
    """The member's chosen Kundli as an instruction the agent's own chart tools can use."""
    if not birth:
        return ""
    parts = [f"{label}: {str(birth[key])[:120]}" for key, label in
             (("name", "Name"), ("date_of_birth", "Date of birth"), ("birth_time", "Time of birth"),
              ("birth_place", "Place of birth")) if birth.get(key)]
    if len(parts) < 4 and not (birth.get("date_of_birth") and birth.get("birth_time") and birth.get("birth_place")):
        return ""
    return ("\n\n[Context from the member's saved Kundli - use these birth details with your chart tools "
            "when the question is about their own chart: " + "; ".join(parts) + ".]")


def _agent_answer(message: str, history: List[Dict[str, str]], language: str,
                  birth: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """One turn with the existing agent. Returns {"text", "model", "usage"}; raises on failure."""
    import agent_graph
    import languages

    lang = languages.normalise(language)
    graph = agent_graph.get_graph()

    messages = [{"role": "assistant" if t.get("role") in ("assistant", "ai") else "user",
                 "content": str(t.get("content") or "")[:4000]}
                for t in history[-20:] if t.get("content")]
    messages.append({"role": "user",
                     "content": agent_graph.rag_grounded_message(message, None) + _context_line(birth)
                     + languages.instruction(lang)})
    result = graph.invoke({"messages": messages}, config={"recursion_limit": 12})
    last = result["messages"][-1]
    text = agent_graph._as_text(last.content)

    usage: Dict[str, int] = {}
    meta = getattr(last, "usage_metadata", None) or {}
    if isinstance(meta, dict):
        for src, dst in (("input_tokens", "input_tokens"), ("output_tokens", "output_tokens")):
            if isinstance(meta.get(src), int):
                usage[dst] = meta[src]
    described = agent_graph.describe()
    return {"text": text, "model": described.get("model"), "usage": usage}


def ask(state: entitlements.State, message: str, history: List[Dict[str, str]], language: str = "en",
        birth: Optional[Dict[str, Any]] = None, idem: Optional[str] = None,
        answer=None) -> Dict[str, Any]:
    """
    One AI Astrologer answer under the allowance. Returns {"reply", "model", "allowance"}.
    Raises entitlements.AccessDenied (unverified / limit), entitlements.StoreUnavailable,
    or AnswerFailed (nothing spent). `answer` replaces the agent in tests.
    """

    if not state.verified:
        raise entitlements.AccessDenied("email_unverified", "Please confirm your e-mail address first.", {})

    if state.premium:
        counter, period, limit = PREMIUM_COUNTER, state.day, PREMIUM_AI_PER_DAY
    else:
        counter, period, limit = FREE_COUNTER, "life", FREE_AI_RESPONSES

    ref = "ai_" + secrets.token_urlsafe(18)
    try:
        reply = durable.rpc("sd_feature_reserve", {
            "p_user_id": state.user_id, "p_counter": counter, "p_period": period,
            "p_report_type": REPORT_TYPE, "p_limit": limit, "p_idem": idem or ref, "p_ref": ref,
            "p_hold_seconds": entitlements.HOLD_SECONDS, "p_label": "AI Astrologer", "p_input": {},
        })
    except durable.DurableError as error:
        logger.error("an AI Astrologer place could not be reserved: %s", error)
        raise entitlements.StoreUnavailable("store") from None

    status = reply.get("status") if isinstance(reply, dict) else None
    if status == "exhausted":
        raise entitlements.AccessDenied("limit_reached", _limit_message(state.premium), allowance(state))
    if status == "duplicate":
        raise entitlements.AccessDenied("duplicate", "This question is already being answered.", {})
    if status != "ok":
        raise entitlements.StoreUnavailable("reply")

    try:
        out = (answer or _agent_answer)(message, history, language, birth)
    except Exception as error:
        entitlements._refund(ref)
        logger.warning("AI Astrologer answer failed for user %s: %s", state.user_id, type(error).__name__)
        raise AnswerFailed(_failure_message(error)) from None

    text = str((out or {}).get("text") or "").strip()
    if not text:
        entitlements._refund(ref)
        raise AnswerFailed("The AI Astrologer could not answer that just now. Nothing was used from "
                           "your allowance. Please try again.")

    summary = {"title": "AI Astrologer answer", "report": REPORT_TYPE}
    if out.get("model"):
        summary["model"] = str(out["model"])[:80]
    for key in ("input_tokens", "output_tokens"):
        value = (out.get("usage") or {}).get(key)
        if isinstance(value, int) and value >= 0:
            summary[key] = value
    try:
        durable.rpc("sd_feature_commit", {"p_ref": ref, "p_summary": summary, "p_result": {}})
    except durable.DurableError as error:
        # Delivered but not recorded: the hold expires on its own, in the member's favour.
        logger.error("AI answer %s delivered but not recorded: %s", ref, error)

    counts = dict(state.counts)
    counts[counter] = int(counts.get(counter, 0)) + 1
    after = entitlements.State(**{**state.__dict__, "counts": counts})
    return {"reply": text, "model": out.get("model"), "allowance": allowance(after)}


def _failure_message(error: BaseException) -> str:
    try:
        import llm_provider
        if isinstance(error, llm_provider.ModelUnavailable):
            return ("The AI Astrologer is busy right now. Nothing was used from your allowance. "
                    "Please try again in a moment.")
        if isinstance(error, llm_provider.ModelMisconfigured):
            return "The AI Astrologer is not available right now. Nothing was used from your allowance."
    except Exception:
        pass
    return "The AI Astrologer could not answer that. Nothing was used from your allowance. Please try again."
