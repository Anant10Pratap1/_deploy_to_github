"""
Sanatan Drishti - lightweight retrieval for the RAG reference corpus.

No embedding API, no vector database, no extra network call: retrieval
runs in-process with a small TF-IDF index built once from the
self-authored reference documents in rag/docs/ and cached in memory for
the life of the process.

Why not call an embeddings API (Gemini or otherwise)?

    * This module has to work no matter which model provider the admin
      panel has active (llm_provider.py is provider-agnostic - Gemini,
      OpenAI, Anthropic, or a local model). Hard-wiring retrieval to one
      provider's embeddings endpoint would break that.
    * It must never be what makes an answer slow, or add a point of
      failure independent of whichever chat model is active. An
      in-process TF-IDF lookup over ~75 short documents takes
      milliseconds; a network round trip to an embeddings API would
      cost more than it saves.
    * It keeps the same minimal-dependency philosophy as store.py: only
      the stdlib and numpy (already a dependency of the astronomy
      engine).

This module answers questions about MEANING - what does Saturn in the
10th house traditionally represent, what is Gajakesari yoga, what does
the number 7 mean in numerology - grounding the model's traditional
interpretation in a fixed, self-authored corpus instead of whatever the
model happens to already "know". It never calculates a position, a
dasha date or a compatibility score; those stay exactly where they were,
in astro_service.py, horoscope.py and guna_milan.py.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

logger = logging.getLogger("sanatan_drishti.rag")

DOCS_DIR = Path(__file__).parent / "docs"

_WORD_RE = re.compile(r"[a-zA-Z0-9']+")
# Digits matter here in a way they would not in general-purpose text
# search: numerology documents are distinguished almost entirely by a
# single digit ("number 7" vs "number 3"), and a plain letters-only
# regex would silently drop that digit and make every numerology
# document look equally relevant.

# A small hand list, not a dependency - good enough for a domain-specific
# corpus this size. Astrology terms (sun, moon, house, sign, ...) are
# deliberately NOT stopped out even though they are common in this
# corpus, because they are exactly the terms retrieval queries use.
_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "in", "on", "for", "to", "is",
    "are", "was", "were", "be", "been", "being", "this", "that", "these",
    "those", "it", "its", "as", "by", "with", "from", "at", "into",
    "about", "their", "your", "his", "her", "they", "them", "which",
    "who", "whom", "also", "not", "no", "but", "so", "than", "then",
    "there", "here", "such", "very", "more", "most", "one", "will",
    "can", "may", "often", "each", "when", "while", "if", "how", "what",
    "all", "some", "any", "every", "much", "many", "just", "only",
}


def _tokenize(text: str) -> List[str]:
    return [
        w.lower() for w in _WORD_RE.findall(text)
        # Single digits ("7", "3") are kept even though len==1 - they
        # are the single most important token in a numerology query.
        # Single letters are still dropped as noise.
        if (len(w) > 1 or w.isdigit()) and w.lower() not in _STOPWORDS
    ]


@dataclass
class Doc:
    slug: str
    category: str
    title: str
    tags: List[str]
    body: str
    path: Path


def _parse_doc(path: Path) -> Doc:
    text = path.read_text(encoding="utf-8")
    title, category, tags, body = "", path.parent.name, [], text

    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            header = text[3:end].strip()
            body = text[end + 4:].lstrip("\n")
            for line in header.splitlines():
                if ":" not in line:
                    continue
                key, _, value = line.partition(":")
                key = key.strip().lower()
                value = value.strip()
                if key == "title":
                    title = value
                elif key == "category":
                    category = value
                elif key == "tags":
                    tags = [t.strip() for t in value.split(",") if t.strip()]

    return Doc(
        slug=path.stem,
        category=category,
        title=title or path.stem.replace("-", " ").title(),
        tags=tags,
        body=body.strip(),
        path=path,
    )


class _Index:
    """A small TF-IDF index with cosine-similarity search."""

    def __init__(self, docs: List[Doc]):
        self.docs = docs
        self.vocab: Dict[str, int] = {}
        self.idf: np.ndarray = np.zeros(0)
        self.doc_vectors: np.ndarray = np.zeros((0, 0))
        self._build()

    def _build(self) -> None:
        doc_tokens = []
        df: Counter = Counter()

        for doc in self.docs:
            # Title and tags are the strongest topical signal for a
            # short retrieval query built from chart facts, so they are
            # weighted in three times over.
            weighted_text = (
                (doc.title + " ") * 3
                + (" ".join(doc.tags) + " ") * 3
                + doc.body
            )
            tokens = _tokenize(weighted_text)
            doc_tokens.append(tokens)
            for term in set(tokens):
                df[term] += 1

        vocab = {term: i for i, term in enumerate(sorted(df))}
        self.vocab = vocab

        n_docs = len(self.docs)
        idf = np.zeros(len(vocab), dtype=np.float64)
        for term, i in vocab.items():
            idf[i] = math.log((1 + n_docs) / (1 + df[term])) + 1.0
        self.idf = idf

        matrix = np.zeros((n_docs, len(vocab)), dtype=np.float64)
        for row, tokens in enumerate(doc_tokens):
            counts = Counter(tokens)
            if not counts:
                continue
            max_count = max(counts.values())
            for term, count in counts.items():
                col = vocab.get(term)
                if col is None:
                    continue
                tf = 0.5 + 0.5 * (count / max_count)   # augmented tf
                matrix[row, col] = tf * idf[col]

        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self.doc_vectors = matrix / norms

    def _query_vector(self, text: str) -> np.ndarray:
        tokens = _tokenize(text)
        counts = Counter(tokens)
        vec = np.zeros(len(self.vocab), dtype=np.float64)
        if not counts:
            return vec
        max_count = max(counts.values())
        for term, count in counts.items():
            col = self.vocab.get(term)
            if col is None:
                continue
            tf = 0.5 + 0.5 * (count / max_count)
            vec[col] = tf * self.idf[col]
        norm = np.linalg.norm(vec)
        return vec / norm if norm else vec

    def search(
        self,
        query: str,
        k: int = 6,
        min_score: float = 0.05,
        category: str | None = None,
    ) -> List[Tuple[Doc, float]]:
        qvec = self._query_vector(query)
        if not qvec.any() or not len(self.docs):
            return []
        scores = self.doc_vectors @ qvec
        if category is not None:
            mask = np.array(
                [doc.category == category for doc in self.docs], dtype=bool,
            )
            scores = np.where(mask, scores, -1.0)
        order = np.argsort(-scores)[: max(k * 3, k)]
        results = [
            (self.docs[i], float(scores[i]))
            for i in order if scores[i] >= min_score
        ]
        return results[:k]

    def get(self, slug: str, category: str | None = None) -> "Doc | None":
        for doc in self.docs:
            if doc.slug == slug and (category is None or doc.category == category):
                return doc
        return None


@lru_cache(maxsize=1)
def _load_index() -> _Index:
    docs = [_parse_doc(path) for path in sorted(DOCS_DIR.rglob("*.md"))]
    if not docs:
        raise RuntimeError(f"no reference documents found under {DOCS_DIR}")
    return _Index(docs)


def retrieve(
    query: str, k: int = 6, category: str | None = None,
) -> List[Doc]:
    """
    Return up to `k` reference documents most relevant to `query`,
    highest similarity first. `category` restricts the search to one
    rag/docs/ subfolder (e.g. "yogas", "rashis") when the caller already
    knows what kind of document it wants.

    Returns [] if the corpus can't be loaded or nothing scores above the
    relevance floor - callers must degrade gracefully. Report generation
    works with zero RAG context exactly as it did before this module
    existed; retrieval only ever adds grounding, it is never load-bearing.
    """
    if not query or not query.strip():
        return []
    try:
        index = _load_index()
    except Exception as error:
        logger.warning("RAG index unavailable: %s", error)
        return []
    return [doc for doc, _ in index.search(query, k=k, category=category)]


def get(slug: str, category: str | None = None) -> "Doc | None":
    """
    Exact document lookup by filename slug (e.g. "saturn", "house-10",
    "jupiter-dasha", "number-7") - used when the caller already knows
    precisely which document it wants rather than needing a search.
    Returns None if the corpus can't be loaded or no document matches.
    """
    try:
        index = _load_index()
    except Exception as error:
        logger.warning("RAG index unavailable: %s", error)
        return None
    return index.get(slug, category=category)


def retrieve_block(query: str, k: int = 6, max_chars: int = 6000) -> str:
    """
    `retrieve()`, formatted as a ready-to-paste prompt block. Returns ""
    when nothing is found, so callers can simply omit the block.
    """
    docs = retrieve(query, k=k)
    if not docs:
        return ""

    parts = []
    budget = max_chars
    for doc in docs:
        chunk = f"### {doc.title}\n{doc.body}".strip()
        if len(chunk) > budget:
            chunk = chunk[:budget].rsplit(" ", 1)[0] + "…"
        parts.append(chunk)
        budget -= len(chunk)
        if budget <= 0:
            break

    return "\n\n".join(parts)


def stats() -> Dict[str, int]:
    """Document count per category - used by selftest / the admin panel."""
    try:
        index = _load_index()
    except Exception:
        return {}
    counts: Counter = Counter(doc.category for doc in index.docs)
    return dict(sorted(counts.items()))
