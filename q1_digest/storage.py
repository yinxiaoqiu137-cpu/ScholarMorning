"""SQLite persistence for cross-run paper deduplication and LLM rating cache."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .models import Paper, RatedPaper


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DigestStore:
    """Stores seen papers (for deduplication) and cached AI ratings."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_papers (
                    paper_id TEXT PRIMARY KEY,
                    doi TEXT DEFAULT '',
                    title_norm TEXT DEFAULT '',
                    journal TEXT DEFAULT '',
                    publication_date TEXT DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rating_cache (
                    cache_key TEXT PRIMARY KEY,
                    paper_id TEXT NOT NULL,
                    interests_hash TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_seen_doi ON seen_papers(doi)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_rating_created ON rating_cache(created_at)"
            )

    @staticmethod
    def normalize_title(title: str) -> str:
        return "".join(ch.lower() for ch in (title or "") if ch.isalnum())

    def prune(self, *, seen_retention_days: int = 60, cache_ttl_days: int = 14) -> None:
        now = datetime.now(timezone.utc)
        seen_cutoff = (now - timedelta(days=seen_retention_days)).isoformat(timespec="seconds")
        cache_cutoff = (now - timedelta(days=cache_ttl_days)).isoformat(timespec="seconds")
        with self._connect() as conn:
            if seen_retention_days > 0:
                conn.execute("DELETE FROM seen_papers WHERE last_seen_at < ?", (seen_cutoff,))
            if cache_ttl_days > 0:
                conn.execute("DELETE FROM rating_cache WHERE created_at < ?", (cache_cutoff,))

    def filter_unseen(self, papers: list[Paper]) -> tuple[list[Paper], int]:
        """Return (unseen_papers, skipped_count) checking paper_id, DOI, and normalized title."""
        if not papers:
            return [], 0
        with self._connect() as conn:
            seen_ids = {
                row["paper_id"]
                for row in conn.execute("SELECT paper_id FROM seen_papers")
            }
            seen_dois = {
                row["doi"].lower()
                for row in conn.execute("SELECT doi FROM seen_papers WHERE doi != ''")
            }
            seen_titles = {
                row["title_norm"]
                for row in conn.execute("SELECT title_norm FROM seen_papers WHERE title_norm != ''")
            }

        unseen: list[Paper] = []
        skipped = 0
        batch_ids: set[str] = set()
        batch_dois: set[str] = set()
        batch_titles: set[str] = set()

        for p in papers:
            doi_key = p.canonical_doi.lower()
            title_key = self.normalize_title(p.title)
            if (
                p.paper_id in seen_ids
                or p.paper_id in batch_ids
                or (doi_key and (doi_key in seen_dois or doi_key in batch_dois))
                or (title_key and (title_key in seen_titles or title_key in batch_titles))
            ):
                skipped += 1
                continue
            unseen.append(p)
            batch_ids.add(p.paper_id)
            if doi_key:
                batch_dois.add(doi_key)
            if title_key:
                batch_titles.add(title_key)

        return unseen, skipped

    def mark_seen(self, papers: list[Paper]) -> None:
        if not papers:
            return
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO seen_papers (
                    paper_id, doi, title_norm, journal, publication_date, first_seen_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(paper_id) DO UPDATE SET
                    last_seen_at = excluded.last_seen_at
                """,
                [
                    (
                        p.paper_id,
                        p.canonical_doi.lower(),
                        self.normalize_title(p.title),
                        p.journal,
                        p.publication_date,
                        now,
                        now,
                    )
                    for p in papers
                ],
            )

    def clear_seen(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM seen_papers")
            return cur.rowcount

    @staticmethod
    def make_cache_key(paper_id: str, interests_hash: str, model_name: str) -> str:
        return f"v2::{paper_id}::{interests_hash}::{model_name}"

    def get_cached_rating(
        self,
        paper: Paper,
        *,
        interests_hash: str,
        model_name: str,
    ) -> RatedPaper | None:
        key = self.make_cache_key(paper.paper_id, interests_hash, model_name)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM rating_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        try:
            data: dict[str, Any] = json.loads(row["payload_json"])
            return RatedPaper(
                paper=paper,
                relevance=str(data.get("relevance", "low")),
                score=int(data.get("score", 30)),
                title_zh=str(data.get("title_zh", paper.title)),
                summary_zh=str(data.get("summary_zh", "")),
                reason_zh=str(data.get("reason_zh", "")),
                subtopics=list(data.get("subtopics", [])),
                method_tag=str(data.get("method_tag", "")),
                rating_source="cache",
                abstract_zh=str(data.get("abstract_zh", "")),
                brief_problem=str(data.get("brief_problem", "")),
                brief_method=str(data.get("brief_method", "")),
                brief_findings=str(data.get("brief_findings", "")),
                brief_takeaway=str(data.get("brief_takeaway", "")),
            )
        except Exception:
            return None

    def put_cached_ratings(
        self,
        rated_papers: list[RatedPaper],
        *,
        interests_hash: str,
        model_name: str,
    ) -> None:
        if not rated_papers:
            return
        now = _utc_now_iso()
        rows = []
        for rp in rated_papers:
            if rp.rating_source not in {"llm", "cache"}:
                continue
            key = self.make_cache_key(rp.paper.paper_id, interests_hash, model_name)
            payload = {
                "relevance": rp.relevance,
                "score": rp.score,
                "title_zh": rp.title_zh,
                "summary_zh": rp.summary_zh,
                "reason_zh": rp.reason_zh,
                "subtopics": rp.subtopics,
                "method_tag": rp.method_tag,
                "abstract_zh": rp.abstract_zh,
                "brief_problem": rp.brief_problem,
                "brief_method": rp.brief_method,
                "brief_findings": rp.brief_findings,
                "brief_takeaway": rp.brief_takeaway,
            }
            rows.append(
                (
                    key,
                    rp.paper.paper_id,
                    interests_hash,
                    model_name,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                )
            )
        if not rows:
            return
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO rating_cache (
                    cache_key, paper_id, interests_hash, model_name, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at
                """,
                rows,
            )
