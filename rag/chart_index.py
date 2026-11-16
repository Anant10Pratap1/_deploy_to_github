"""
Per-person RAG: index of ONE person's own generated report.

The general retriever (rag/retriever.py) answers "what does Saturn in the
10th traditionally mean?" from the self-authored corpus.  This module
answers "when is MY best window for a job change?" from the facts and
timing analysis that were generated for that person's chart.

Flow
----
report_service.generate_report -> deep.attach(chart)          computes insights
                               -> chart_index.register(...)   stores sections + report text
/chat (with chart_id)          -> chart_index.grounding_block() puts the most relevant
                                  chunks of THAT person's report in front of the model,
                                  with strict answering rules.

Retrieval is the same in-process TF-IDF as the corpus (no embeddings API,
no network).  On top of similarity, a small topic router pins whole
sections: a question about jobs always gets the career section and the
career timing windows, whatever the wording, because for "which year /
which month" a missed chunk means a wrong answer, not a worse one.

Storage: memory LRU + one JSON file per chart under <ML dir>/charts, kept
7 days and capped at 300 files. Set SD_CHART_CACHE=0 for memory only.
Files contain derived analysis text and a hash id, not the person's name.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

from rag import retriever

TTL_SECONDS = 7 * 24 * 3600
MAX_FILES = 300
MAX_MEMORY = 200

_LOCK = threading.RLock()
_MEM: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_IDX: Dict[str, Any] = {}


def chart_id_for(name: str, dob: str, birth_time: str, place: str) -> str:
    """Stable 16-hex PERSON KEY from normalised birth data (same person -> same key).

    This is server-side bookkeeping only (it de-duplicates the trait-feedback
    labels so one person cannot count as several charts). It is derived from
    guessable inputs, so it must NEVER be handed to a browser or accepted as
    a credential - see new_chart_id() (Stage 1 finding: guessable chart_id).
    """
    key = "|".join(re.sub(r"\s+", " ", (x or "").strip().lower()) for x in (name, dob, birth_time, place))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


person_key_for = chart_id_for


def new_chart_id() -> str:
    """Fresh unguessable 16-hex id for ONE generated report.

    It is a bearer capability: only whoever generated the report receives it,
    and knowing someone's birth details does not let you compute it. 64 random
    bits, with the per-visitor request quotas, is not enumerable.
    """
    return secrets.token_hex(8)


def _dir() -> Optional[Path]:
    if os.environ.get("SD_CHART_CACHE", "1") == "0":
        return None
    from jyotish import learning
    p = Path(learning.ml_dir()) / "charts"
    try:
        p.mkdir(parents=True, exist_ok=True)
        return p
    except OSError:
        return None


def _purge(d: Path) -> None:
    try:
        files = sorted(d.glob("*.json"), key=lambda f: f.stat().st_mtime)
        now = time.time()
        for f in files:
            if now - f.stat().st_mtime > TTL_SECONDS:
                f.unlink(missing_ok=True)
        files = sorted(d.glob("*.json"), key=lambda f: f.stat().st_mtime)
        for f in files[: max(0, len(files) - MAX_FILES)]:
            f.unlink(missing_ok=True)
    except OSError:
        pass


def register(chart_id: str, sections: List[Dict[str, str]], report_markdown: str = "",
             meta: Optional[Dict[str, Any]] = None) -> str:
    entry = {"t": time.time(), "sections": sections, "report": report_markdown or "",
             "meta": meta or {}}
    with _LOCK:
        _MEM[chart_id] = entry
        _MEM.move_to_end(chart_id)
        _IDX.pop(chart_id, None)
        while len(_MEM) > MAX_MEMORY:
            old, _ = _MEM.popitem(last=False)
            _IDX.pop(old, None)
    d = _dir()
    if d is not None:
        try:
            tmp = d / f"{chart_id}.json.tmp"
            tmp.write_text(json.dumps(entry), encoding="utf-8")
            os.replace(tmp, d / f"{chart_id}.json")
            _purge(d)
        except OSError:
            pass
    return chart_id


def get(chart_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not chart_id or not re.fullmatch(r"[0-9a-f]{16}", chart_id):
        return None
    with _LOCK:
        e = _MEM.get(chart_id)
        if e is not None:
            _MEM.move_to_end(chart_id)
            return e
    d = _dir()
    if d is not None:
        f = d / f"{chart_id}.json"
        try:
            if time.time() - f.stat().st_mtime <= TTL_SECONDS:
                e = json.loads(f.read_text(encoding="utf-8"))
                with _LOCK:
                    _MEM[chart_id] = e
                return e
        except (OSError, ValueError):
            return None
    return None


# ----------------------------------------------------------------------
# chunking
# ----------------------------------------------------------------------

_SPLIT_WINDOW = re.compile(r"(?=Window \d+:)")
_SPLIT_TRAIT = re.compile(r"(?<=\.)\s+(?=[A-Z][A-Za-z &/()\-]+: (?:very strong|strong|moderate|mild|low) \()")


def chunk_sections(sections: List[Dict[str, str]]) -> List[retriever.Doc]:
    docs: List[retriever.Doc] = []
    for s in sections:
        sid, title, text = s["id"], s["title"], s["text"]
        parts: List[str]
        if sid.startswith("timing_"):
            pieces = _SPLIT_WINDOW.split(text)
            head, wins = pieces[0].strip(), [p.strip() for p in pieces[1:]]
            parts = [head] + [f"{head.split('.')[0]}. {w}" for w in wins]
        elif sid == "traits":
            parts = [p.strip() for p in _SPLIT_TRAIT.split(text) if p.strip()]
        else:
            parts = [text]
        for i, part in enumerate(parts):
            docs.append(retriever.Doc(slug=f"{sid}-{i}", category=sid, title=title,
                                      tags=[sid, title.lower()], body=part, path=Path(sid)))
    return docs


def _index(chart_id: str, entry: Dict[str, Any]):
    with _LOCK:
        idx = _IDX.get(chart_id)
        if idx is None:
            docs = chunk_sections(entry["sections"])
            if entry.get("report"):
                for i, para in enumerate(p for p in entry["report"].split("\n\n") if len(p.strip()) > 80):
                    docs.append(retriever.Doc(slug=f"report-{i}", category="report", title="Written report",
                                              tags=["report"], body=para.strip(), path=Path("report")))
            idx = retriever._Index(docs) if docs else None
            _IDX[chart_id] = idx
        return idx


# ----------------------------------------------------------------------
# topic router
# ----------------------------------------------------------------------

TOPICS = {
    "career": (r"\b(job|jobs|career|work|profession|promotion|business|employ\w*|salary|boss|company|"
               r"startup|entrepreneur\w*|government|field|industry|occupation|vocation|role)\b",
               ["career", "timing_career", "dominant", "dasha"]),
    "marriage": (r"\b(marry|marri\w+|relationship|partner\w*|spouse|wife|husband|love|girlfriend|boyfriend|"
                 r"dating|romance|romantic|single|engage\w*|divorce|7th|seventh|mangal|manglik)\b",
                 ["relationship", "timing_marriage", "dasha"]),
    "wealth": (r"\b(money|wealth|income|savings?|rich|finance|financial|invest\w*|earn\w*|profit)\b",
               ["timing_wealth", "career", "dasha"]),
    "relocation": (r"\b(abroad|foreign|overseas|relocat\w+|settle|immigrat\w+|move|travel|visa|nri)\b",
                   ["timing_relocation", "dasha"]),
    "education": (r"\b(study|studies|exam\w*|education|degree|college|university|learn\w*|course)\b",
                  ["timing_education", "traits"]),
    "children": (r"\b(child|children|kids?|baby|son|daughter|pregnan\w+)\b", ["timing_children"]),
    "traits": (r"\b(personality|nature|character|trait\w*|temperament|strength\w*|weakness\w*|leader\w*|"
               r"dominant|jealous\w*|anger|ego|self[- ]respect|swabhimani|ruling|planet\w*)\b",
               ["traits", "dominant", "overview"]),
    "dasha": (r"\b(dasha|period|mahadasha|antardasha|running|current phase|phase|when)\b", ["dasha"]),
    "reliability": (r"\b(accura\w+|reliab\w+|birth time|exact time|sure|confiden\w+|precise|precision)\b",
                    ["reliability", "astronomy"]),
}

WHEN = re.compile(r"\b(when|which (?:month|year)|what (?:month|year)|how soon|how long|by when|timing|date)\b", re.I)


def route(question: str) -> List[str]:
    """Ordered list of section ids that must accompany this question."""
    q = question.lower()
    sids: List[str] = []
    for _, (rx, ids) in TOPICS.items():
        if re.search(rx, q, re.I):
            for i in ids:
                if i not in sids:
                    sids.append(i)
    if WHEN.search(q) and "dasha" not in sids:
        sids.append("dasha")
    return sids


RULES = """
YOU ARE ANSWERING FROM THIS PERSON'S OWN GENERATED REPORT (below). Rules:
1. Dates, months, years, windows, scores, placements and periods must be copied from the report extracts
   exactly. Never invent, shift or round a date. If the extracts do not contain what is asked, say that
   the report does not cover it, and offer what it does cover.
2. Lead with the direct answer (e.g. the specific window: month-year to month-year), then the reasons the
   report gives for it, then one or two practical suggestions. Mark practical suggestions as your own advice,
   not as part of the chart.
3. Everything about timing is a TRADITIONAL INDICATION produced from dasha periods and transits, not a
   guarantee. Say so briefly, once. Mention the birth-time-sensitivity note when the question depends on
   divisional charts or exact rising degree.
4. Where the report gives several windows, rank them as the report ranks them and explain how they differ.
5. Do not give medical, legal or investment instructions. Do not predict death or illness.
6. If a trait was rated using the person's own self-description, say it is partly self-reported.
""".strip()


def grounding_block(chart_id: Optional[str], question: str, k: int = 5, max_chars: int = 7000) -> str:
    """Prompt block with the most relevant extracts of this person's report; '' if unknown id."""
    entry = get(chart_id)
    if entry is None:
        return ""
    sections = {s["id"]: s for s in entry["sections"]}
    pinned = route(question)
    picked: List[str] = []
    used = 0
    for sid in ["overview"] + pinned:
        if sid in sections and sid not in picked:
            t = f"[{sections[sid]['title']}]\n{sections[sid]['text']}"
            if used + len(t) > max_chars * 0.8 and picked:
                continue
            picked.append(sid)
            used += len(t)
    parts = [f"[{sections[sid]['title']}]\n{sections[sid]['text']}" for sid in picked]
    idx = _index(chart_id, entry)
    if idx is not None:
        seen = set(picked)
        for doc, score in idx.search(question, k=k, min_score=0.08):
            if doc.category in seen:
                continue
            t = f"[{doc.title}]\n{doc.body}"
            if used + len(t) > max_chars:
                break
            parts.append(t)
            used += len(t)
    return (f"{RULES}\n\nchart_id: {chart_id}\n\nREPORT EXTRACTS\n===============\n\n"
            + "\n\n".join(parts))
