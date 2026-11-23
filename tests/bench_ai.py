"""
AI Astrologer - local processing benchmark (the model itself is mocked).

    python3 tests/bench_ai.py [--quiet]

Measures what Sanatan Drishti does before and after the model call, for representative
questions: building the chart facts (first question = a cold chart, later ones = the per-birth
cache), the question focus, the references and the prompt; and how big the prompt is. Gemini's
own latency is measured in production from the "AI answer: ... model_ms=" log lines, because this
sandbox has no Gemini key. Runs on the offline ephemeris, so chart time here is a lower bound.
"""

import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import offline_engine  # noqa: E402

QUESTIONS = ["When will my career improve?", "How is my married life going to be?", "Is this a good year for money?",
             "What does my current dasha mean?", "Should I study abroad?", "Tell me about my health this year.",
             "Which planet is strongest in my chart?", "Is this month good to buy a house?"]
BIRTH = {"name": "Bench Person", "date_of_birth": "15-05-1990", "birth_time": "10:00 AM", "birth_place": "Delhi, India"}


def main():
    quiet = "--quiet" in sys.argv
    offline_engine.load()
    import astrologer
    import llm_provider

    class Reply:
        content = "Your 10th lord sits in the 5th house. " * 8
        usage_metadata = {"input_tokens": 0, "output_tokens": 120}

    calls = []

    def fake(messages, **kw):
        calls.append(kw)
        return Reply(), "mock"

    saved = llm_provider.invoke_active
    llm_provider.invoke_active = fake
    rows = []
    try:
        with offline_engine.active():
            astrologer._CHARTS.clear()
            for i, q in enumerate(QUESTIONS):
                t0 = time.perf_counter()
                msgs = astrologer.build_messages(q, [], "en", BIRTH, "quick")
                prep = (time.perf_counter() - t0) * 1000
                out = astrologer._agent_answer(q, [], "en", BIRTH, "quick")
                rows.append({"q": q, "prep_ms": round(prep, 1), "cold": i == 0,
                             "prompt_chars": sum(len(m.content) for m in msgs),
                             "focus": "FOCUS for this question" in msgs[-1].content, "model_calls": 1,
                             "answer_prep_ms": out["timing"]["prepare_ms"]})
    finally:
        llm_provider.invoke_active = saved
    warm = [r["prep_ms"] for r in rows if not r["cold"]]
    summary = {"questions": len(rows), "cold_prep_ms": rows[0]["prep_ms"],
               "warm_prep_ms_median": round(statistics.median(warm), 1),
               "warm_prep_ms_p95": round(sorted(warm)[max(0, int(len(warm) * 0.95) - 1)], 1),
               "prompt_chars_median": int(statistics.median(r["prompt_chars"] for r in rows)),
               "model_calls_per_answer": 1, "focus_hits": sum(r["focus"] for r in rows),
               "settings": {"temperature": calls[0].get("temperature"), "max_output_tokens": calls[0].get("max_output_tokens"),
                            "attempt_timeout": calls[0].get("attempt_timeout"), "deadline": calls[0].get("deadline_seconds"),
                            "thinking": calls[0].get("thinking_level")}}
    if not quiet:
        for r in rows:
            print(f"{r['prep_ms']:8.1f} ms  {r['prompt_chars']:6d} chars  focus={r['focus']!s:5}  {r['q']}")
    print(json.dumps(summary))
    return 0 if summary["warm_prep_ms_median"] < 1500 else 1


if __name__ == "__main__":
    sys.exit(main())
