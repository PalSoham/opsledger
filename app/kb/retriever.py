"""Pure-Python BM25 retriever over section-chunked operational policy documents.

Why pure Python BM25?
- Zero extra ML/vector dependencies, fast startup, deterministic scoring.
- Every chunk keeps its exact doc_id and section number for inline citations.
- Easy to inspect and explain in an execution trace or live interview.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

DEFAULT_POLICIES_DIR = Path(__file__).resolve().parents[2] / "docs" / "policies"

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "by",
    "is", "are", "was", "were", "be", "been", "as", "at", "from", "if", "that",
    "this", "it", "its", "can", "may", "must", "will", "do", "does", "what",
    "how", "when", "where", "who", "which", "about", "my", "our", "your", "i",
    "we", "they", "me", "you", "there", "then", "than", "any", "all", "no",
}

def _normalize_token(tok: str) -> str:
    """Tiny suffix trimmer so plurals/inflections match cleanly."""
    if len(tok) <= 3:
        return tok
    for suffix in ("ings", "ing", "tion", "ment", "ed", "es", "s"):
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 3:
            return tok[: -len(suffix)]
    return tok


def tokenize(text: str) -> list[str]:
    """Lowercase, keep letters/digits separated by spaces, drop stopwords, lightly stem."""
    cleaned = "".join(ch if ch.isalnum() else " " for ch in text.lower())
    return [_normalize_token(t) for t in cleaned.split() if t not in STOPWORDS]


def _parse_section_header(line: str) -> Optional[tuple[str, str]]:
    """Parse headings like '## 2.1 Restocking Fee' into ('2.1', 'Restocking Fee')."""
    if not line.startswith("## "):
        return None
    parts = line[3:].strip().split(maxsplit=1)
    if len(parts) != 2:
        return None
    sec_num, heading = parts[0], parts[1].strip()
    is_valid_number = (
        sec_num[0].isdigit()
        and all(ch.isdigit() or ch == "." for ch in sec_num)
    )
    if not is_valid_number:
        return None
    return sec_num, heading


def _parse_frontmatter(raw_text: str) -> tuple[dict[str, str], str]:
    """Parse minimal --- key: value --- frontmatter from a markdown file."""
    if not raw_text.startswith("---"):
        return {}, raw_text
    parts = raw_text.split("---", 2)
    if len(parts) < 3:
        return {}, raw_text
    meta: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return meta, parts[2].strip()


@dataclass(frozen=True)
class PolicyChunk:
    doc_id: str
    title: str
    section: str
    section_title: str
    effective_date: str
    supersedes: str
    text: str
    score: float = 0.0

    @property
    def citation(self) -> str:
        return f"{self.doc_id} §{self.section}"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["citation"] = self.citation
        data["score"] = round(self.score, 4)
        return data


@dataclass(frozen=True)
class SearchResult:
    query: str
    chunks: list[PolicyChunk]
    max_score: float
    low_confidence: bool
    term_coverage: float = 0.0


class PolicyRetriever:
    """BM25 retriever over section-level chunks from markdown policy files."""

    def __init__(
        self,
        policies_dir: Optional[Path] = None,
        k1: float = 1.5,
        b: float = 0.75,
        low_confidence_threshold: float = 1.5,
        min_term_coverage: float = 0.6,
    ) -> None:
        self.policies_dir = Path(policies_dir or DEFAULT_POLICIES_DIR)
        self.k1 = k1
        self.b = b
        self.low_confidence_threshold = low_confidence_threshold
        self.min_term_coverage = min_term_coverage

        self.chunks: list[PolicyChunk] = []
        self._doc_tokens: list[list[str]] = []
        self._term_freqs: list[Counter[str]] = []
        self._doc_freq: Counter[str] = Counter()
        self._avg_dl: float = 0.0

        self._load_and_index()

    def _load_and_index(self) -> None:
        if not self.policies_dir.exists():
            raise FileNotFoundError(f"Policies directory not found: {self.policies_dir}")

        for md_path in sorted(self.policies_dir.glob("*.md")):
            raw = md_path.read_text(encoding="utf-8")
            meta, body = _parse_frontmatter(raw)
            doc_id = meta.get("doc_id", md_path.stem)
            title = meta.get("title", md_path.stem)
            effective_date = meta.get("effective_date", "unknown")
            supersedes = meta.get("supersedes", "")

            current_section: Optional[str] = None
            current_heading: Optional[str] = None
            buf: list[str] = []

            def flush() -> None:
                if current_section is None:
                    return
                text = "\n".join(buf).strip()
                if not text:
                    return
                self.chunks.append(
                    PolicyChunk(
                        doc_id=doc_id,
                        title=title,
                        section=current_section,
                        section_title=current_heading or "",
                        effective_date=effective_date,
                        supersedes=supersedes,
                        text=text,
                    )
                )

            for line in body.splitlines():
                header = _parse_section_header(line.strip())
                if header:
                    flush()
                    current_section, current_heading = header
                    buf = []
                else:
                    buf.append(line)
            flush()

        # Build BM25 index (repeat heading/title tokens once to favor section matches)
        for chunk in self.chunks:
            weighted_text = (
                f"{chunk.doc_id} {chunk.title} "
                f"{chunk.section_title} {chunk.section_title} "
                f"{chunk.text}"
            )
            tokens = tokenize(weighted_text)
            self._doc_tokens.append(tokens)
            tf = Counter(tokens)
            self._term_freqs.append(tf)
            for term in tf:
                self._doc_freq[term] += 1

        total_len = sum(len(t) for t in self._doc_tokens)
        self._avg_dl = (total_len / len(self._doc_tokens)) if self._doc_tokens else 1.0

    def _idf(self, term: str) -> float:
        n_docs = len(self.chunks)
        df = self._doc_freq.get(term, 0)
        return math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))

    def search(self, query: str, top_k: int = 5) -> SearchResult:
        """Return top_k policy sections ranked by BM25 score."""
        q_tokens = tokenize(query)
        if not q_tokens or not self.chunks:
            return SearchResult(
                query=query,
                chunks=[],
                max_score=0.0,
                low_confidence=True,
                term_coverage=0.0,
            )

        unique_q = set(q_tokens)
        matched_in_kb = sum(1 for term in unique_q if self._doc_freq.get(term, 0) > 0)
        term_coverage = round(matched_in_kb / len(unique_q), 4)

        scored: list[PolicyChunk] = []
        for idx, chunk in enumerate(self.chunks):
            tf = self._term_freqs[idx]
            dl = len(self._doc_tokens[idx])
            score = 0.0
            for term in unique_q:
                freq = tf.get(term, 0)
                if freq == 0:
                    continue
                idf = self._idf(term)
                denom = freq + self.k1 * (1.0 - self.b + self.b * (dl / self._avg_dl))
                score += idf * (freq * (self.k1 + 1.0)) / denom
            if score > 0:
                scored.append(
                    PolicyChunk(
                        doc_id=chunk.doc_id,
                        title=chunk.title,
                        section=chunk.section,
                        section_title=chunk.section_title,
                        effective_date=chunk.effective_date,
                        supersedes=chunk.supersedes,
                        text=chunk.text,
                        score=score,
                    )
                )

        scored.sort(key=lambda c: c.score, reverse=True)
        top_chunks = scored[:top_k]
        max_score = top_chunks[0].score if top_chunks else 0.0
        low_confidence = (
            max_score < self.low_confidence_threshold
            or term_coverage < self.min_term_coverage
        )
        return SearchResult(
            query=query,
            chunks=top_chunks,
            max_score=round(max_score, 4),
            low_confidence=low_confidence,
            term_coverage=term_coverage,
        )

    def document_count(self) -> int:
        return len({c.doc_id for c in self.chunks})

    def get_by_citation(self, doc_id: str, section: str) -> Optional[PolicyChunk]:
        for c in self.chunks:
            if c.doc_id == doc_id and c.section == section:
                return c
        return None


_retriever_instance: Optional[PolicyRetriever] = None


def get_retriever() -> PolicyRetriever:
    """Singleton accessor so the policy index is built once per process."""
    global _retriever_instance
    if _retriever_instance is None:
        _retriever_instance = PolicyRetriever()
    return _retriever_instance
