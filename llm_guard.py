"""
Checks on what a language model sent back (pure Python; no model library is
imported, so every rule here is unit-testable offline).

Stage 2 / Batch C. Stage 1 found that a model reply was accepted as long as
the HTTP call returned: a reply cut off by the output-token limit, an empty
reply, a reply blocked by a safety filter, or a reply with sections missing
or out of order was published to the customer as the finished reading. The
functions below turn those cases into named problems, so llm_provider can
move to the next model and report_service can decide whether what it has is
good enough to show, with an honest notice for anything missing.

Nothing here talks to a network or spends money.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

# Finish reasons that mean "stopped because of the token limit" across the
# providers we support (Gemini, OpenAI-compatible, Anthropic).
TRUNCATED_REASONS = {"max_tokens", "length", "max_output_tokens", "model_length"}
# ...and "the provider refused / filtered the output".
BLOCKED_REASONS = {"safety", "content_filter", "recitation", "prohibited_content",
                   "blocklist", "spii", "refusal", "image_safety"}
# Normal endings.
OK_REASONS = {"stop", "end_turn", "stop_sequence", "tool_use", "tool_calls", "function_call", ""}


def text_of(content: Any) -> str:
    """Plain text of a model message's content (string or list of parts)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                # Gemini/Anthropic text parts. Thinking / tool parts carry no "text" of ours.
                if item.get("type") in (None, "text") and item.get("text"):
                    parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content)


def _norm(reason: Any) -> str:
    return str(reason or "").strip().lower().replace(" ", "_")


def finish_reason(response: Any) -> str:
    """The provider's stated reason for stopping, lower-cased, or '' if it gave none."""
    meta = getattr(response, "response_metadata", None) or {}
    if isinstance(meta, dict):
        for key in ("finish_reason", "stop_reason", "finishReason"):
            if meta.get(key):
                return _norm(meta[key])
    info = getattr(response, "generation_info", None) or {}
    if isinstance(info, dict) and info.get("finish_reason"):
        return _norm(info["finish_reason"])
    return ""


def usage_of(response: Any) -> Dict[str, Optional[int]]:
    """Token counts the provider reported; None where it did not report them."""
    raw = getattr(response, "usage_metadata", None)
    if not isinstance(raw, dict):
        meta = getattr(response, "response_metadata", None) or {}
        raw = meta.get("token_usage") or meta.get("usage") or {} if isinstance(meta, dict) else {}

    def pick(*names: str) -> Optional[int]:
        for n in names:
            v = raw.get(n) if isinstance(raw, dict) else None
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)) and v >= 0:
                return int(v)
        return None

    inp = pick("input_tokens", "prompt_tokens", "prompt_token_count")
    out = pick("output_tokens", "completion_tokens", "candidates_token_count")
    total = pick("total_tokens", "total_token_count")
    if total is None and inp is not None and out is not None:
        total = inp + out
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": total}


# ----------------------------------------------------------------------
# Section structure
# ----------------------------------------------------------------------

_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*(?:(\d{1,2})\s*[.)]\s*)?(.+?)\s*#*\s*$")


def _clean(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower().replace("*", "").replace("_", " ")).strip()


def split_sections(text: str) -> List[Dict[str, Any]]:
    """
    Split a Markdown reply into [{"number", "title", "body"}] by its headings.
    Text before the first heading is returned with number None and title ''.
    """
    out: List[Dict[str, Any]] = []
    cur: Dict[str, Any] = {"number": None, "title": "", "body": []}
    in_fence = False
    for line in (text or "").splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else _HEADING.match(line)
        if m:
            out.append(cur)
            cur = {"number": int(m.group(1)) if m.group(1) else None,
                   "title": m.group(2).strip().strip("*").strip(), "body": []}
        else:
            cur["body"].append(line)
    out.append(cur)
    result = []
    for sec in out:
        body = "\n".join(sec["body"]).strip()
        if sec["title"] or body:
            result.append({"number": sec["number"], "title": sec["title"], "body": body})
    return result


@dataclass
class Check:
    ok: bool
    text: str
    problems: List[str] = field(default_factory=list)       # machine codes
    finish: str = ""
    usage: Dict[str, Optional[int]] = field(default_factory=dict)
    sections_found: List[str] = field(default_factory=list)
    sections_missing: List[str] = field(default_factory=list)
    sections_empty: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)       # noticed, but not a reason to reject
    usable_partial: bool = False

    def summary(self) -> str:
        return ", ".join(self.problems) if self.problems else "ok"


def check_reading(response: Any, expected_sections: Optional[Sequence[str]] = None,
                  min_chars: int = 40, min_section_chars: int = 20) -> Check:
    """
    Judge one model reply.

    Problem codes (reject the reply): empty, too_short, truncated, blocked,
    missing_sections, empty_sections. Warnings (kept, but reported):
    out_of_order, unexpected_sections.

    `usable_partial` is True when the reply is cut short or incomplete but
    what IS there is a clean prefix of the expected sections, so it can be shown
    with an honest notice instead of being thrown away.
    """
    text = text_of(getattr(response, "content", response)).strip()
    finish = finish_reason(response)
    check = Check(ok=False, text=text, finish=finish, usage=usage_of(response))

    if finish in BLOCKED_REASONS:
        check.problems.append("blocked")
    if finish in TRUNCATED_REASONS:
        check.problems.append("truncated")
    if not text:
        check.problems.append("empty")
    elif len(text) < min_chars:
        check.problems.append("too_short")

    if expected_sections and text:
        want = [_clean(n) for n in expected_sections]
        found = [s for s in split_sections(text) if s["title"]]

        def index_of(sec: Dict[str, Any]) -> Optional[int]:
            """Which expected section a heading is. The number wins over the title,
            because in a non-English reading the model translates the titles but
            keeps '## 3.' (the prompt asks for numbered headings)."""
            n = sec["number"]
            if n is not None and 1 <= n <= len(want):
                return n - 1
            t = _clean(sec["title"])
            return want.index(t) if t in want else None

        mapped = [(index_of(sec), sec) for sec in found]
        # first occurrence wins if a heading repeats
        first: Dict[int, Dict[str, Any]] = {}
        for i, sec in mapped:
            if i is not None and i not in first:
                first[i] = sec

        check.sections_missing = [expected_sections[i] for i in range(len(want)) if i not in first]
        if check.sections_missing:
            check.problems.append("missing_sections")

        # Not fatal: an extra heading (a closing summary the prompt forbade) or a
        # different order does not make the sections that ARE there wrong.
        order = [i for i, _ in mapped if i is not None]
        if order != sorted(order) or len(set(order)) != len(order):
            check.warnings.append("out_of_order")
        if any(i is None for i, _ in mapped):
            check.warnings.append("unexpected_sections")

        empties = [expected_sections[i] for i, sec in first.items() if len(sec["body"]) < min_section_chars]
        if empties:
            check.sections_empty = empties
            check.problems.append("empty_sections")

        # A clean prefix: expected sections 1..k all present with a body.
        k = 0
        for i in range(len(want)):
            sec = first.get(i)
            if sec is None or len(sec["body"]) < min_section_chars:
                break
            k += 1
        # the last section present may itself have been cut mid-sentence
        if finish in TRUNCATED_REASONS and k:
            k -= 1
        check.usable_partial = (
            "blocked" not in check.problems and 1 <= k < len(want)
        )
        check.sections_found = [expected_sections[i] for i in range(len(want)) if i in first]
        if check.usable_partial:
            check.sections_found = [expected_sections[i] for i in range(k)]

    check.ok = not check.problems
    return check


def check_chat(response: Any) -> Check:
    """A chat turn: needs text, or tool calls; must not be blocked or cut off."""
    check = check_reading(response, None, min_chars=1)
    calls = getattr(response, "tool_calls", None)
    if calls and "empty" in check.problems:
        check.problems.remove("empty")
    check.ok = not check.problems
    return check


def truncation_notice(missing: Sequence[str]) -> str:
    """Markdown shown in place of sections the model did not finish."""
    names = ", ".join(missing)
    return (
        "> **Part of this reading could not be completed just now.** "
        f"The following sections are missing: {names}. "
        "Your chart and kundli below are complete. Please submit the form again to try for the full reading."
    )
