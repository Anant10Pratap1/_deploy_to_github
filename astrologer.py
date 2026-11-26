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
import os
import secrets
import threading
from collections import OrderedDict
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


# Speed: one model call with the facts already in it (no tool round-trips), a short per-model
# timeout so a stalled model is abandoned quickly for the next one in the chain, and low
# "thinking" for conversation. Accuracy: the member's chart is calculated here by the engine
# and handed to the model as fixed facts it must quote, never recompute. Every setting lives in
# config.py (SD_AI_*).
ANSWER_DEADLINE_SECONDS = config.AI_DEADLINE_SECONDS
ANSWER_ATTEMPT_SECONDS = config.AI_ATTEMPT_SECONDS
ANSWER_THINKING = config.AI_THINKING_LEVEL
MODES = {"quick": {"tokens": config.AI_QUICK_TOKENS, "refs": 1500,
                   "format": "Answer in about 100-180 words: two or three short paragraphs or a few bullets."},
         "detailed": {"tokens": config.AI_DETAILED_TOKENS, "refs": 3000,
                      "format": "Answer in about 250-450 words with short headed parts: the chart factors, "
                                "the timing (dasha and transits), and what to do."}}
ANSWER_MAX_TOKENS = MODES["detailed"]["tokens"]          # older name, kept for callers and tests

# The prompt is modular: these rules, then the response format for the chosen mode, then the
# verified chart facts, the focus for this question, references, and the question itself.
ASTROLOGER_RULES = """
You are the Sanatan Drishti AI Astrologer: a warm, precise Vedic (Jyotish) astrologer who explains
a person's own calculated chart in plain language.

Work in this order before you write:
1. Read the CHART FACTS (calculated by the Sanatan Drishti engine, sidereal Lahiri). They are
   verified: quote them exactly. Never recalculate, guess or invent a position, house, nakshatra,
   dasha period, date or yoga. If something you would need is not listed, say so.
2. Use the FOCUS lines: the houses, lords and planets that this question is about.
3. Check the running Mahadasha, Antardasha and Pratyantardasha, and today's transits when timing matters.
4. Then answer the question that was asked, naming each factor you rely on ("Saturn in your 10th
   house", "Rahu Mahadasha, Sun Antardasha until 6 Jul 2027").

Style: speak to the person ("your"), natural and specific, no filler, no repetition, no generic
horoscope lines. Separate what the chart shows (fact) from what tradition reads into it
(interpretation). End with one practical suggestion.
If no CHART FACTS are given and the question is personal, answer in general terms and ask them to
choose their saved Kundli in "Answer for" (or generate one) for a personal reading.
Limits: traditional interpretation for reflection, never a certainty. No predictions of death,
illness outcomes or exact events; no medical, legal or financial instructions (suggest a qualified
professional).
""".strip()

SIGN_ORDER = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra", "Scorpio", "Sagittarius",
              "Capricorn", "Aquarius", "Pisces"]
SIGN_LORDS = ["Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury", "Venus", "Mars", "Jupiter", "Saturn",
              "Saturn", "Jupiter"]
HOUSE_MEANING = {1: "self, body", 2: "wealth, family, speech", 3: "effort, siblings, short travel",
                 4: "home, mother, comforts", 5: "children, learning, romance", 6: "work, service, illness, rivals",
                 7: "marriage, partners", 8: "longevity, sudden change, shared money", 9: "fortune, dharma, higher study",
                 10: "career, status", 11: "gains, network", 12: "losses, expenses, foreign lands, moksha"}
# Which houses and karaka planets a question is about (keyword -> houses, planets).
TOPICS = [
    (("career", "job", "work", "business", "promotion", "profession", "naukri", "office", "boss"),
     (10, 6, 2, 11), ("Sun", "Saturn", "Mercury")),
    (("marriage", "married", "spouse", "wife", "husband", "partner", "relationship", "love", "shaadi", "vivah"),
     (7, 2, 8, 5), ("Venus", "Jupiter", "Moon")),
    (("money", "wealth", "finance", "income", "rich", "savings", "investment", "property", "dhan"),
     (2, 11, 5, 9), ("Jupiter", "Venus")),
    (("health", "illness", "disease", "sick", "fitness", "swasthya"), (1, 6, 8, 12), ("Sun", "Moon", "Saturn")),
    (("study", "education", "exam", "college", "degree", "padhai"), (4, 5, 9), ("Mercury", "Jupiter")),
    (("child", "children", "baby", "son", "daughter", "santan"), (5, 9), ("Jupiter",)),
    (("travel", "abroad", "foreign", "visa", "settle", "videsh"), (3, 9, 12), ("Rahu", "Moon")),
    (("home", "house", "mother", "vehicle", "land"), (4,), ("Moon", "Venus")),
]


def question_focus(message: str, chart: Dict[str, Any]) -> List[str]:
    """FOCUS lines: for the topics this question touches, each house's sign, its lord and where that
    lord sits, and the planets in it - all read from the calculated chart."""
    text = (message or "").lower()
    planets = chart.get("planets") or {}
    asc = (chart.get("ascendant") or {}).get("sign")
    if asc not in SIGN_ORDER:
        return []
    houses, karakas = [], []
    for words, hs, ps in TOPICS:
        if any(w in text for w in words):
            houses += [h for h in hs if h not in houses]
            karakas += [p for p in ps if p not in karakas]
    if not houses:
        return []
    where = {p.get("name"): p for p in planets.values() if isinstance(p, dict)}
    out = []
    a = SIGN_ORDER.index(asc)
    for h in houses:
        sign = SIGN_ORDER[(a + h - 1) % 12]
        lord = SIGN_LORDS[(a + h - 1) % 12]
        lord_at = where.get(lord, {})
        inside = [n for n, p in where.items() if p.get("house") == h]
        out.append(f"- {h}th house ({HOUSE_MEANING[h]}): {sign}, lord {lord} in house {lord_at.get('house', '?')} "
                   f"({lord_at.get('sign', '?')}); planets in it: {', '.join(inside) or 'none'}")
    for k in karakas:
        p = where.get(k)
        if p:
            out.append(f"- Karaka {k}: {p.get('sign')}, house {p.get('house')}"
                       + (", retrograde" if p.get("retrograde") and k not in ("Rahu", "Ketu") else ""))
    return out


def _fmt_date(value: Any) -> str:
    return str(value or "")[:10]


_CHARTS: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_CHARTS_LOCK = threading.Lock()
CHART_CACHE_SIZE = 128


def _birth_chart(birth: Dict[str, Any]) -> Dict[str, Any]:
    """The calculated chart for these birth details, kept in memory (a chart depends only on the
    birth details, so it is safe to reuse; nothing personal is cached across different births).
    A conversation's follow-up questions then skip the geocoding and the ephemeris."""
    import report_producers as producers
    b = producers.birth_from(birth)
    key = (b["name"], b["date_of_birth"], b["birth_time"], b["birth_place"].strip().lower())
    with _CHARTS_LOCK:
        hit = _CHARTS.get(key)
        if hit is not None:
            _CHARTS.move_to_end(key)
            return hit
    chart = producers._chart(b)
    with _CHARTS_LOCK:
        _CHARTS[key] = chart
        while len(_CHARTS) > CHART_CACHE_SIZE:
            _CHARTS.popitem(last=False)
    return chart


def chart_facts(birth: Optional[Dict[str, Any]], now=None, question: str = "") -> str:
    """The member's chart, running dasha and today's transits as plain facts for the model, plus
    FOCUS lines for what the question is about. "" if unavailable."""
    if not birth:
        return ""
    from datetime import datetime, timezone
    import report_producers as producers
    try:
        chart = _birth_chart(birth)
    except Exception as error:
        logger.warning("chart facts unavailable: %s", type(error).__name__)
        return ""
    now = now or datetime.now(timezone.utc)
    bp = chart.get("birth_profile") or {}
    asc = chart.get("ascendant") or {}
    lines = [f"Name: {bp.get('name') or birth.get('name') or '-'}",
             f"Born: {bp.get('local_datetime', '')} at {bp.get('resolved_place') or birth.get('birth_place', '')}"
             f" (UTC{bp.get('utc_offset', '')})",
             f"Lagna (Ascendant): {asc.get('sign')} {float(asc.get('degree_in_sign') or 0):.1f} deg, "
             f"nakshatra {(asc.get('nakshatra') or {}).get('name')} pada {(asc.get('nakshatra') or {}).get('pada')}",
             "Planets (sign, degree, house from Lagna, nakshatra-pada):"]
    for key in ("sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu", "ketu"):
        p = (chart.get("planets") or {}).get(key)
        if not p:
            continue
        nak = p.get("nakshatra") or {}
        retro = ", retrograde" if p.get("retrograde") and key not in ("rahu", "ketu") else ""
        lines.append(f"- {p.get('name', key.title())}: {p.get('sign')} {float(p.get('degree') or 0):.1f} deg, "
                     f"house {p.get('house')}, {nak.get('name')}-{nak.get('pada')}{retro}")
    moon_sign = ((chart.get("planets") or {}).get("moon") or {}).get("sign")
    if moon_sign:
        lines.append(f"Moon sign (rashi): {moon_sign}")
    try:
        chain = producers.dasha_timeline(chart, now)["chain"]
    except Exception as error:
        logger.warning("dasha timeline unavailable: %s", type(error).__name__)
        chain = []
    if chain:
        names = ("Mahadasha", "Antardasha", "Pratyantardasha")
        lines.append("Current Vimshottari dasha: " + ", ".join(
            f"{n['lord']} {names[i]} ({n['start'].date().isoformat()} to {n['end'].date().isoformat()})"
            for i, n in enumerate(chain)))
        nxt = [c for c in (chain[0].get("children") or []) if c["start"] > chain[-1]["start"]][:2] if len(chain) > 1 else []
        if nxt:
            lines.append("Next antardashas: " + ", ".join(
                f"{c['lord']} from {c['start'].date().isoformat()}" for c in nxt))
    yogas = ((chart.get("yogas") or {}).get("yogas")) or []
    if yogas:
        lines.append("Yogas formed: " + "; ".join(f"{y.get('name')} ({y.get('meaning', '')})" for y in yogas[:8]))
    if moon_sign:
        try:
            import public_routes
            import rashifal
            sky = public_routes.sky_now(lat=None, lon=None)
            g = rashifal.for_sign(moon_sign, sky["planets"])
            lines.append(f"Today's transits counted from the Moon sign ({sky['computed_at'][:10]}):")
            for t in g["transits"]:
                verdict = ("favourable" if t["favourable"] is True else "unfavourable" if t["favourable"] is False
                           else "Moon")
                lines.append(f"- {t['graha']} in {t['sign']}, house {t['house']} from Moon ({verdict})")
        except Exception as error:
            logger.info("transits unavailable for the astrologer: %s", type(error).__name__)
    lines.append(f"Today's date (UTC): {now.date().isoformat()}")
    out = "CHART FACTS (calculated by the engine - quote, never change):\n" + "\n".join(lines)
    focus = question_focus(question, chart) if question else []
    if focus:
        out += "\n\nFOCUS for this question (from the same chart):\n" + "\n".join(focus)
    return out


def _references(message: str, max_chars: int = 2500) -> str:
    """Classical reference passages for the question (in-process TF-IDF, milliseconds)."""
    try:
        from rag import retriever
        return retriever.retrieve_block(message, k=4, max_chars=max_chars) or ""
    except Exception as error:
        logger.info("references unavailable for the astrologer: %s", type(error).__name__)
        return ""


def _as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(i.get("text", "") if isinstance(i, dict) else str(i) for i in content
                         if (isinstance(i, dict) and i.get("text")) or isinstance(i, str))
    return str(content or "")


def build_messages(message: str, history: List[Dict[str, str]], language: str,
                   birth: Optional[Dict[str, Any]], mode: str = "quick") -> List[Any]:
    """The prompt, in separate parts: rules + format (system), recent turns, then one user turn
    carrying the verified chart facts and focus, the references, and the question."""
    import languages
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    cfg = MODES.get(mode) or MODES["quick"]
    lang = languages.normalise(language)
    messages: List[Any] = [SystemMessage(content=ASTROLOGER_RULES + "\n\nFormat: " + cfg["format"])]
    for t in history[-8:]:                         # recent turns only; older ones add cost, not context
        text = str(t.get("content") or "")[:1500]
        if text:
            messages.append(AIMessage(content=text) if t.get("role") in ("assistant", "ai")
                            else HumanMessage(content=text))
    parts = []
    facts = chart_facts(birth, question=message)
    if facts:
        parts.append(facts)
    refs = _references(message, cfg["refs"])
    if refs:
        parts.append("REFERENCE (classical Jyotish meanings from the Sanatan Drishti corpus; background, "
                     "never a replacement for the chart facts):\n" + refs)
    parts.append("QUESTION: " + message)
    messages.append(HumanMessage(content="\n\n".join(parts) + languages.instruction(lang)))
    return messages


def _agent_answer(message: str, history: List[Dict[str, str]], language: str,
                  birth: Optional[Dict[str, Any]], mode: str = "quick") -> Dict[str, Any]:
    """One answer: a single model call carrying the chart facts and the classical references.
    Returns {"text", "model", "usage", "timing"}; raises the provider's errors."""
    import time
    import llm_provider

    cfg = MODES.get(mode) or MODES["quick"]
    t0 = time.perf_counter()
    messages = build_messages(message, history, language, birth, mode)
    t1 = time.perf_counter()
    response, model_name = llm_provider.invoke_active(
        messages, max_output_tokens=cfg["tokens"], deadline_seconds=ANSWER_DEADLINE_SECONDS,
        attempt_timeout=ANSWER_ATTEMPT_SECONDS, thinking_level=ANSWER_THINKING or None,
        temperature=config.AI_TEMPERATURE,
        prefer=config.AI_QUICK_MODELS if mode == "quick" else None)
    t2 = time.perf_counter()
    text = _as_text(response.content)

    usage: Dict[str, int] = {}
    meta = getattr(response, "usage_metadata", None) or {}
    if isinstance(meta, dict):
        for key in ("input_tokens", "output_tokens"):
            if isinstance(meta.get(key), int):
                usage[key] = meta[key]
    timing = {"prepare_ms": round((t1 - t0) * 1000), "model_ms": round((t2 - t1) * 1000)}
    # One line per answer, for the latency benchmark in the server logs (no question text).
    logger.info("AI answer: mode=%s model=%s prepare_ms=%d model_ms=%d in=%s out=%s chart=%s",
                mode, model_name, timing["prepare_ms"], timing["model_ms"], usage.get("input_tokens", "-"),
                usage.get("output_tokens", "-"), "yes" if birth else "no")
    return {"text": text, "model": model_name, "usage": usage, "timing": timing}


def ask(state: entitlements.State, message: str, history: List[Dict[str, str]], language: str = "en",
        birth: Optional[Dict[str, Any]] = None, idem: Optional[str] = None,
        answer=None, mode: str = "quick") -> Dict[str, Any]:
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
        mode = mode if mode in MODES else "quick"
        out = answer(message, history, language, birth) if answer else _agent_answer(message, history, language,
                                                                                     birth, mode)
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
