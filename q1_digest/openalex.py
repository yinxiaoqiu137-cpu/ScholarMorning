"""Fetch recent papers from OpenAlex by verified Q1 journal Source ID / ISSN
and optionally enrich missing abstracts via Crossref."""

from __future__ import annotations

import html
import os
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from typing import Any, Callable

from .http_client import HttpClient
from .models import Journal, Paper

OPENALEX_WORKS_URL = "https://api.openalex.org/works"
OPENALEX_SOURCES_URL = "https://api.openalex.org/sources"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"
EPMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
S2_PAPER_URL = "https://api.semanticscholar.org/graph/v1/paper/DOI:"
ELSEVIER_ARTICLE_URL = "https://api.elsevier.com/content/article/doi/"
ELSEVIER_ABSTRACT_URL = "https://api.elsevier.com/content/abstract/doi/"

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

_NOISE_TITLE_PREFIXES = (
    "erratum",
    "corrigendum",
    "correction to",
    "retraction",
    "editorial board",
    "issue information",
    "table of contents",
    "author index",
    "subject index",
    "front matter",
    "back matter",
    "cover image",
    "list of reviewers",
    "acknowledgment of reviewers",
)


def reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Reconstruct plain-text abstract from OpenAlex abstract_inverted_index."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    max_pos = -1
    for positions in inverted_index.values():
        if positions:
            m = max(positions)
            if m > max_pos:
                max_pos = m
    if max_pos < 0:
        return ""
    words = [""] * (max_pos + 1)
    for token, positions in inverted_index.items():
        for pos in positions:
            if 0 <= pos <= max_pos:
                words[pos] = token
    text = " ".join(w for w in words if w)
    text = _WS_RE.sub(" ", text).strip()
    return _strip_abstract_prefix(text)


def clean_jats_abstract(raw_abstract: str) -> str:
    """Strip JATS/XML tags from Crossref abstract text."""
    if not raw_abstract:
        return ""
    text = _TAG_RE.sub(" ", raw_abstract)
    text = html.unescape(text)
    text = _WS_RE.sub(" ", text).strip()
    return _strip_abstract_prefix(text)


def _strip_abstract_prefix(text: str) -> str:
    for prefix in ("Abstract:", "Abstract ", "ABSTRACT:", "ABSTRACT ", "Summary:", "Summary "):
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def _is_noise_work(title: str, work: dict[str, Any]) -> bool:
    if work.get("is_paratext") or work.get("is_retracted"):
        return True
    low = title.strip().lower()
    if len(low) < 12:
        return True
    return any(low.startswith(prefix) for prefix in _NOISE_TITLE_PREFIXES)


def resolve_missing_source_ids(
    journals: list[Journal],
    http: HttpClient,
    *,
    mailto: str = "",
) -> list[Journal]:
    """If a user added a custom journal with only ISSN, resolve its OpenAlex Source ID."""
    resolved: list[Journal] = []
    for j in journals:
        if not j.enabled:
            continue
        if j.openalex_id:
            resolved.append(j)
            continue
        issn = j.issn_l or (j.issns[0] if j.issns else "")
        if not issn:
            resolved.append(j)
            continue
        try:
            params: dict[str, Any] = {"filter": f"issn:{issn}", "per-page": 1}
            if mailto:
                params["mailto"] = mailto
            data = http.get_json(OPENALEX_SOURCES_URL, params=params)
            hits = data.get("results", [])
            if hits:
                j.openalex_id = str(hits[0].get("id", "")).replace("https://openalex.org/", "")
        except Exception:
            pass
        resolved.append(j)
    return resolved


def _parse_openalex_work(
    work: dict[str, Any],
    source_map: dict[str, Journal],
    issn_map: dict[str, Journal],
) -> Paper | None:
    title = _WS_RE.sub(" ", html.unescape(str(work.get("display_name") or work.get("title") or ""))).strip()
    if not title or _is_noise_work(title, work):
        return None

    work_id = str(work.get("id", "")).replace("https://openalex.org/", "").strip()
    if not work_id:
        return None

    primary_loc = work.get("primary_location") or {}
    source = primary_loc.get("source") or {}
    source_id = str(source.get("id", "")).replace("https://openalex.org/", "").strip()
    source_issn_l = str(source.get("issn_l") or "").strip()

    matched_journal = source_map.get(source_id) or issn_map.get(source_issn_l)
    journal_name = (
        matched_journal.name
        if matched_journal
        else str(source.get("display_name") or "Unknown Journal").strip()
    )
    journal_cat = matched_journal.category if matched_journal else ""
    issn_l = matched_journal.issn_l if matched_journal else source_issn_l

    authors: list[str] = []
    for authorship in work.get("authorships") or []:
        author_obj = authorship.get("author") or {}
        name = str(author_obj.get("display_name") or "").strip()
        if name:
            authors.append(name)

    abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
    abstract_source = "openalex" if abstract else "none"

    doi = str(work.get("doi") or "").strip()
    landing_url = str(primary_loc.get("landing_page_url") or "").strip()
    oa_info = work.get("open_access") or {}
    oa_pdf = str(primary_loc.get("pdf_url") or oa_info.get("oa_url") or "").strip()

    keywords: list[str] = []
    for kw in work.get("keywords") or []:
        dn = str(kw.get("display_name") or "").strip()
        if dn:
            keywords.append(dn)
    if not keywords:
        for topic in (work.get("topics") or [])[:4]:
            dn = str(topic.get("display_name") or "").strip()
            if dn:
                keywords.append(dn)

    pub_date = str(work.get("publication_date") or "").strip()
    pub_year = work.get("publication_year")
    if not isinstance(pub_year, int):
        pub_year = None

    return Paper(
        paper_id=work_id,
        title=title,
        journal=journal_name,
        journal_category=journal_cat,
        issn_l=issn_l,
        publication_date=pub_date,
        publication_year=pub_year,
        doi=doi,
        url=landing_url,
        oa_pdf_url=oa_pdf,
        authors=authors,
        abstract=abstract,
        abstract_source=abstract_source,
        work_type=str(work.get("type") or "article"),
        cited_by_count=int(work.get("cited_by_count") or 0),
        keywords=keywords[:6],
    )


def fetch_recent_papers(
    journals: list[Journal],
    http: HttpClient,
    *,
    days: int = 14,
    max_papers: int = 250,
    article_types: list[str] | None = None,
    mailto: str = "",
    today: date | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> tuple[list[Paper], date, date]:
    """Fetch recent papers across all enabled journals from OpenAlex."""
    end_date = today or date.today()
    start_date = end_date - timedelta(days=max(1, days))

    active = resolve_missing_source_ids(journals, http, mailto=mailto)
    if not active:
        return [], start_date, end_date

    source_map = {j.openalex_id: j for j in active if j.openalex_id}
    issn_map: dict[str, Journal] = {}
    for j in active:
        if j.issn_l:
            issn_map[j.issn_l] = j
        for code in j.issns:
            issn_map[code] = j

    source_ids = [j.openalex_id for j in active if j.openalex_id]
    fallback_issns = [j.issn_l for j in active if not j.openalex_id and j.issn_l]

    types = article_types or ["article", "review"]
    type_filter = "|".join(types)

    query_batches: list[str] = []
    # Keep each batch small (8 journals) so 14-day results stay well under OpenAlex's
    # 200-item single-page limit (OpenAlex requires an API key for cursor paging past page 1).
    for i in range(0, len(source_ids), 8):
        chunk = "|".join(source_ids[i : i + 8])
        query_batches.append(f"primary_location.source.id:{chunk}")
    for i in range(0, len(fallback_issns), 8):
        chunk = "|".join(fallback_issns[i : i + 8])
        query_batches.append(f"primary_location.source.issn:{chunk}")

    openalex_api_key = os.environ.get("OPENALEX_API_KEY", "").strip()

    select_fields = (
        "id,doi,title,display_name,publication_date,publication_year,type,"
        "is_paratext,is_retracted,cited_by_count,primary_location,open_access,"
        "authorships,abstract_inverted_index,keywords,topics"
    )

    papers: list[Paper] = []
    seen_ids: set[str] = set()

    for idx, source_filter in enumerate(query_batches, start=1):
        cursor: str | None = "*" if openalex_api_key else None
        page_num = 1
        while len(papers) < max_papers:
            filter_parts = [
                source_filter,
                f"from_publication_date:{start_date.isoformat()}",
                f"to_publication_date:{end_date.isoformat()}",
                "is_paratext:false",
                "is_retracted:false",
            ]
            if type_filter:
                filter_parts.append(f"type:{type_filter}")

            params: dict[str, Any] = {
                "filter": ",".join(filter_parts),
                "sort": "publication_date:desc",
                "per-page": min(200, max_papers - len(papers)),
                "select": select_fields,
            }
            if openalex_api_key:
                params["api_key"] = openalex_api_key
                if cursor:
                    params["cursor"] = cursor
            else:
                params["page"] = page_num
            if mailto:
                params["mailto"] = mailto

            if on_progress:
                on_progress(f"正在向 OpenAlex 查询批次 {idx}/{len(query_batches)}（已获取 {len(papers)} 篇）...")

            try:
                data = http.get_json(OPENALEX_WORKS_URL, params=params)
            except Exception:
                # If paging past page 1 fails (e.g. 401 without key), keep page-1 results and continue
                if page_num > 1 or (cursor and cursor != "*"):
                    break
                raise

            results = data.get("results") or []
            if not results:
                break

            for work in results:
                paper = _parse_openalex_work(work, source_map, issn_map)
                if paper and paper.paper_id not in seen_ids:
                    seen_ids.add(paper.paper_id)
                    papers.append(paper)
                    if len(papers) >= max_papers:
                        break

            if not openalex_api_key:
                # Without an OpenAlex API key, stay on page 1 (up to 200 newest works per 8-journal batch)
                break

            meta = data.get("meta") or {}
            next_cursor = meta.get("next_cursor")
            if not next_cursor or next_cursor == cursor:
                break
            cursor = str(next_cursor)
            page_num += 1

    # Sort newest first, then journal name
    papers.sort(key=lambda p: (p.publication_date or "", p.journal), reverse=True)
    return papers, start_date, end_date


_META_PATTERNS = (
    re.compile(
        r'<meta[^>]+name=["\'](?:citation_abstract|dc\.Description|DC\.Description|prism\.teaser)["\'][^>]+content=["\']([^"\']{100,})["\']',
        re.IGNORECASE,
    ),
    re.compile(
        r'<meta[^>]+content=["\']([^"\']{100,})["\'][^>]+name=["\'](?:citation_abstract|dc\.Description|DC\.Description|prism\.teaser)["\']',
        re.IGNORECASE,
    ),
    re.compile(
        r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']{120,})["\']',
        re.IGNORECASE,
    ),
)


def _extract_public_meta_abstract(page_html: str) -> str:
    """Extract publicly exposed academic abstract metadata from a publisher landing page."""
    if not page_html:
        return ""
    for pat in _META_PATTERNS:
        m = pat.search(page_html)
        if m:
            txt = clean_jats_abstract(m.group(1))
            # Skip boilerplate site slogans
            low = txt.lower()
            if len(txt) >= 100 and "sciencedirect" not in low[:40] and "cookie" not in low[:40]:
                return txt
    return ""


def enrich_missing_abstracts_crossref(
    papers: list[Paper],
    http: HttpClient,
    *,
    max_requests: int = 60,
    max_workers: int = 8,
    mailto: str = "",
) -> int:
    """Multi-source polite abstract enrichment for papers missing abstracts on OpenAlex:
    0) Optional Elsevier APIs  1) Crossref API  2) Europe PMC API  3) Semantic Scholar API  4) Public publisher <meta> tags.
    Uses a fast zero-retry HTTP client so enrichment never stalls on 429s or slow endpoints."""
    candidates = [p for p in papers if not p.abstract and p.canonical_doi][:max_requests]
    if not candidates:
        return 0

    fast_http = HttpClient(
        timeout=5.0,
        max_retries=0,
        proxy_url=http.proxy_url,
        user_agent=http.user_agent,
    )
    elsevier_key = os.environ.get("ELSEVIER_API_KEY", "").strip()

    def _fetch_one(paper: Paper) -> tuple[Paper, str, str]:
        doi = paper.canonical_doi
        doi_enc = urllib.parse.quote(doi, safe="")

        # 0. Official Elsevier APIs (ScienceDirect on campus IP / VPN, then Scopus)
        if elsevier_key and doi.startswith("10.1016/"):
            for endpoint, root_key in (
                (f"{ELSEVIER_ARTICLE_URL}{doi_enc}?view=META_ABS", "full-text-retrieval-response"),
                (f"{ELSEVIER_ABSTRACT_URL}{doi_enc}", "abstracts-retrieval-response"),
            ):
                try:
                    el = fast_http.get_json(
                        endpoint,
                        headers={"X-ELS-APIKey": elsevier_key, "Accept": "application/json"},
                        timeout=5.0,
                    )
                    core = ((el.get(root_key) or {}).get("coredata") or {})
                    cleaned = clean_jats_abstract(str(core.get("dc:description") or ""))
                    if len(cleaned) >= 60:
                        return paper, cleaned, "elsevier"
                except Exception:
                    pass

        # 1. Crossref API (free)
        try:
            params = {"mailto": mailto} if mailto else None
            data = fast_http.get_json(f"{CROSSREF_WORKS_URL}/{doi_enc}", params=params, timeout=5.0)
            raw_abs = (data.get("message") or {}).get("abstract") or ""
            cleaned = clean_jats_abstract(str(raw_abs))
            if len(cleaned) >= 60:
                return paper, cleaned, "crossref"
        except Exception:
            pass

        # 2. Europe PMC API (free; strong coverage for health and behavioral sciences)
        try:
            epmc = fast_http.get_json(
                EPMC_SEARCH_URL,
                params={"query": f'DOI:"{doi}"', "resultType": "core", "format": "json"},
                timeout=4.0,
            )
            hits = (epmc.get("resultList") or {}).get("result") or []
            if hits:
                cleaned = clean_jats_abstract(str(hits[0].get("abstractText") or ""))
                if len(cleaned) >= 60:
                    return paper, cleaned, "europepmc"
        except Exception:
            pass

        # 3. Semantic Scholar Graph API (free)
        try:
            s2_data = fast_http.get_json(
                f"{S2_PAPER_URL}{doi_enc}",
                params={"fields": "abstract"},
                timeout=4.0,
            )
            s2_abs = _WS_RE.sub(" ", str(s2_data.get("abstract") or "")).strip()
            if len(s2_abs) >= 60:
                return paper, _strip_abstract_prefix(s2_abs), "semanticscholar"
        except Exception:
            pass

        # 4. Polite public HTML <meta> abstract check (respects 403/blocks without bypassing)
        try:
            req = urllib.request.Request(
                f"https://doi.org/{doi}",
                headers={
                    "User-Agent": fast_http.user_agent,
                    "Accept": "text/html,application/xhtml+xml;q=0.9",
                },
            )
            with fast_http._opener.open(req, timeout=4.0) as resp:
                raw_html = resp.read(200_000).decode("utf-8", errors="replace")
            meta_abs = _extract_public_meta_abstract(raw_html)
            if len(meta_abs) >= 100:
                return paper, meta_abs, "publisher_meta"
        except Exception:
            pass

        return paper, "", ""

    enriched = 0
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        futures = [pool.submit(_fetch_one, p) for p in candidates]
        for fut in as_completed(futures):
            paper, abstract, source = fut.result()
            if abstract:
                paper.abstract = abstract
                paper.abstract_source = source
                enriched += 1
    return enriched
