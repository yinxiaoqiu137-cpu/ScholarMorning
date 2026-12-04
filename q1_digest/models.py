"""Core data models for Q1 Paper Digest."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class Journal:
    """A tracked academic journal."""

    name: str
    issn_l: str
    issns: list[str] = field(default_factory=list)
    openalex_id: str = ""
    publisher: str = ""
    category: str = ""
    quartile: str = "Q1"
    note: str = ""
    enabled: bool = True


@dataclass(slots=True)
class Paper:
    """A paper retrieved from OpenAlex (and optionally enriched via Crossref)."""

    paper_id: str  # OpenAlex work ID, e.g. W4401234567
    title: str
    journal: str
    journal_category: str = ""
    issn_l: str = ""
    publication_date: str = ""  # YYYY-MM-DD
    publication_year: int | None = None
    doi: str = ""
    url: str = ""
    oa_pdf_url: str = ""
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    abstract_source: str = ""  # openalex | crossref | none
    work_type: str = "article"
    cited_by_count: int = 0
    keywords: list[str] = field(default_factory=list)

    @property
    def canonical_doi(self) -> str:
        raw = (self.doi or "").strip()
        for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
            if raw.lower().startswith(prefix):
                return raw[len(prefix):].strip()
        return raw

    @property
    def best_url(self) -> str:
        if self.canonical_doi:
            return f"https://doi.org/{self.canonical_doi}"
        if self.url:
            return self.url
        return f"https://openalex.org/{self.paper_id}"


@dataclass(slots=True)
class RatedPaper:
    """A paper after LLM (or offline heuristic) rating, structured brief, and full Chinese abstract translation."""

    paper: Paper
    relevance: str  # high | medium | low | off_topic
    score: int  # 0 - 100
    title_zh: str
    summary_zh: str
    reason_zh: str
    subtopics: list[str] = field(default_factory=list)
    method_tag: str = ""
    rating_source: str = "llm"  # llm | cache | heuristic
    abstract_zh: str = ""
    brief_problem: str = ""
    brief_method: str = ""
    brief_findings: str = ""
    brief_takeaway: str = ""

    @property
    def has_structured_brief(self) -> bool:
        return bool(
            self.brief_problem or self.brief_method or self.brief_findings or self.brief_takeaway
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "paper": asdict(self.paper),
            "relevance": self.relevance,
            "score": self.score,
            "title_zh": self.title_zh,
            "summary_zh": self.summary_zh,
            "reason_zh": self.reason_zh,
            "subtopics": self.subtopics,
            "method_tag": self.method_tag,
            "rating_source": self.rating_source,
            "abstract_zh": self.abstract_zh,
            "brief_problem": self.brief_problem,
            "brief_method": self.brief_method,
            "brief_findings": self.brief_findings,
            "brief_takeaway": self.brief_takeaway,
        }


@dataclass(slots=True)
class DigestRunSummary:
    """Summary metrics for a digest generation run."""

    generated_at: str
    date_from: str
    date_to: str
    days_window: int
    journals_queried: int
    total_fetched: int
    skipped_seen: int
    abstracts_enriched_crossref: int
    rated_total: int
    high_count: int
    medium_count: int
    low_count: int
    off_topic_count: int
    llm_mode: str
    model_name: str
    warnings: list[str] = field(default_factory=list)
