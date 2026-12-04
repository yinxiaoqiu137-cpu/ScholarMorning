"""Self-contained offline HTML & Markdown digest renderer with 5 switchable reading themes."""

from __future__ import annotations

import html
import json
from typing import Iterable

from .models import DigestRunSummary, RatedPaper

THEMES = [
    ("fresh", "清新 Fresh"),
    ("editorial", "期刊 Editorial"),
    ("swiss", "极简 Swiss"),
    ("calm", "宁静 Calm"),
    ("night", "夜读 Night"),
]


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _format_authors(authors: list[str], max_show: int = 5) -> str:
    if not authors:
        return "作者信息待补"
    if len(authors) <= max_show:
        return ", ".join(authors)
    return ", ".join(authors[:max_show]) + f" 等 {len(authors)} 位作者"


def _safe_json_for_script(obj: object) -> str:
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("<!--", "<\\!--")
    )


def _render_card(rp: RatedPaper) -> str:
    p = rp.paper
    pid = _esc(p.paper_id)
    title_zh = _esc(rp.title_zh or p.title)
    title_en = _esc(p.title)
    show_en = (rp.title_zh or "").strip().lower() != p.title.strip().lower()
    journal = _esc(p.journal)
    pub_date = _esc(p.publication_date or "日期未知")
    authors = _esc(_format_authors(p.authors))
    reason = _esc(rp.reason_zh)
    summary = _esc(rp.summary_zh)
    abstract_en = _esc(p.abstract)
    best_url = _esc(p.best_url)
    oa_pdf = _esc(p.oa_pdf_url)

    badge_map = {
        "high": ("高相关", "badge-high"),
        "medium": ("中相关", "badge-medium"),
        "low": ("低相关", "badge-low"),
        "off_topic": ("领域外", "badge-off"),
    }
    badge_label, badge_cls = badge_map.get(rp.relevance, ("未分级", "badge-low"))

    tags_html_parts = [f'<span class="badge {badge_cls}">{badge_label} · {rp.score}</span>']
    if rp.method_tag:
        tags_html_parts.append(f'<span class="tag tag-method">{_esc(rp.method_tag)}</span>')
    for tag in rp.subtopics:
        tags_html_parts.append(f'<span class="tag tag-topic">{_esc(tag)}</span>')
    source_labels = {
        "crossref": "Crossref 补全摘要",
        "europepmc": "Europe PMC 补全摘要",
        "semanticscholar": "Semantic Scholar 补全摘要",
        "elsevier": "Elsevier 官方摘要",
        "publisher_meta": "出版商元数据补全",
        "web_search": "联网核验摘要",
    }
    if p.abstract_source in source_labels:
        tags_html_parts.append(f'<span class="tag tag-meta">{source_labels[p.abstract_source]}</span>')
    elif not p.abstract and not rp.abstract_zh:
        tags_html_parts.append('<span class="tag tag-meta">仅标题/元数据</span>')

    search_blob = _esc(
        " ".join(
            [
                rp.title_zh,
                p.title,
                p.journal,
                " ".join(p.authors),
                rp.summary_zh,
                rp.reason_zh,
                rp.brief_problem,
                rp.brief_method,
                rp.brief_findings,
                rp.brief_takeaway,
                rp.abstract_zh[:500],
                " ".join(rp.subtopics),
                rp.method_tag,
                p.abstract[:400],
            ]
        ).lower()
    )
    topics_attr = _esc("|".join(rp.subtopics))

    pdf_btn = (
        f'<a class="action-link" href="{oa_pdf}" target="_blank" rel="noopener">📄 开放全文 PDF</a>'
        if oa_pdf and oa_pdf != best_url
        else ""
    )

    brief_rows: list[str] = []
    if rp.brief_problem:
        brief_rows.append(
            f'<div class="brief-row"><span class="brief-label">📌 研究问题</span><div class="brief-val">{_esc(rp.brief_problem)}</div></div>'
        )
    if rp.brief_method:
        brief_rows.append(
            f'<div class="brief-row"><span class="brief-label">🧪 样本与方法</span><div class="brief-val">{_esc(rp.brief_method)}</div></div>'
        )
    if rp.brief_findings:
        brief_rows.append(
            f'<div class="brief-row"><span class="brief-label">💡 核心发现</span><div class="brief-val">{_esc(rp.brief_findings)}</div></div>'
        )
    if rp.brief_takeaway:
        brief_rows.append(
            f'<div class="brief-row"><span class="brief-label">🎯 对你的启发</span><div class="brief-val">{_esc(rp.brief_takeaway)}</div></div>'
        )

    if brief_rows:
        body_block = (
            f'<div class="brief-card"><div class="brief-head">📋 结构化文献汇报</div>{"".join(brief_rows)}</div>'
        )
    else:
        parts = []
        if reason:
            parts.append(f'<div class="reason-box"><strong>推荐理由：</strong>{reason}</div>')
        if summary:
            parts.append(f'<p class="summary-zh">{summary}</p>')
        body_block = "".join(parts)

    abstract_zh_block = (
        f"""
        <div class="abstract-zh-box">
          <div class="abstract-zh-head">📖 完整中文摘要译文</div>
          <p class="abstract-zh-text">{_esc(rp.abstract_zh)}</p>
        </div>
        """
        if rp.abstract_zh
        else ""
    )

    abstract_block = (
        f"""
        <details class="abstract-box">
          <summary>展开英文原始摘要</summary>
          <p class="abstract-text">{abstract_en}</p>
        </details>
        """
        if abstract_en
        else ""
    )

    en_title_block = f'<div class="title-en">{title_en}</div>' if show_en else ""

    return f"""
    <article class="paper-card rel-{_esc(rp.relevance)}"
             data-id="{pid}"
             data-rel="{_esc(rp.relevance)}"
             data-journal="{journal}"
             data-topics="{topics_attr}"
             data-search="{search_blob}">
      <div class="card-top">
        <div class="tag-row">{"".join(tags_html_parts)}</div>
        <div class="card-controls">
          <button type="button" class="icon-btn btn-star" data-action="star" data-id="{pid}" title="收藏这篇论文">☆ 收藏</button>
          <button type="button" class="icon-btn btn-read" data-action="read" data-id="{pid}" title="标记为已读">✓ 已读</button>
        </div>
      </div>

      <h3 class="title-zh"><a href="{best_url}" target="_blank" rel="noopener">{title_zh}</a></h3>
      {en_title_block}

      <div class="meta-line">
        <span class="meta-journal">{journal}</span>
        <span class="dot">·</span>
        <span>{pub_date}</span>
        <span class="dot">·</span>
        <span class="meta-authors">{authors}</span>
      </div>

      {body_block}
      {abstract_zh_block}
      {abstract_block}

      <div class="card-footer">
        <a class="action-link primary-link" href="{best_url}" target="_blank" rel="noopener">↗ 原文页面 / DOI</a>
        {pdf_btn}
        <button type="button" class="action-link copy-btn" data-action="apa" data-id="{pid}">📋 复制 APA 引用</button>
      </div>
    </article>
    """


def _render_section(
    section_id: str,
    title: str,
    subtitle: str,
    papers: list[RatedPaper],
    *,
    collapsed: bool = False,
) -> str:
    count = len(papers)
    cards_html = "\n".join(_render_card(rp) for rp in papers) if papers else (
        '<div class="empty-note">本分区暂无新论文。</div>'
    )
    if collapsed:
        return f"""
        <section class="digest-section" id="{section_id}">
          <details class="section-fold">
            <summary class="section-fold-summary">
              <span class="section-title">{_esc(title)} <span class="count-pill">{count}</span></span>
              <span class="section-sub">{_esc(subtitle)}</span>
            </summary>
            <div class="card-list">{cards_html}</div>
          </details>
        </section>
        """
    return f"""
    <section class="digest-section" id="{section_id}">
      <div class="section-header">
        <h2>{_esc(title)} <span class="count-pill">{count}</span></h2>
        <p class="section-sub">{_esc(subtitle)}</p>
      </div>
      <div class="card-list">{cards_html}</div>
    </section>
    """


def render_html_digest(
    rated_papers: list[RatedPaper],
    summary: DigestRunSummary,
    *,
    default_theme: str = "fresh",
) -> str:
    """Render a complete, self-contained offline HTML reading digest."""
    theme = default_theme if default_theme in {t[0] for t in THEMES} else "fresh"

    high_papers = [r for r in rated_papers if r.relevance == "high"]
    med_papers = [r for r in rated_papers if r.relevance == "medium"]
    low_papers = [r for r in rated_papers if r.relevance == "low"]
    off_papers = [r for r in rated_papers if r.relevance == "off_topic"]

    journal_names = sorted({r.paper.journal for r in rated_papers})
    journal_options = "\n".join(
        f'<option value="{_esc(j)}">{_esc(j)}</option>' for j in journal_names
    )

    # Dynamically collect top subtopic tags present in this digest (up to 8 pills)
    topic_counts: dict[str, int] = {}
    for r in rated_papers:
        for tag in r.subtopics:
            if tag:
                topic_counts[tag] = topic_counts.get(tag, 0) + 1
    all_subtopics = [
        tag for tag, _ in sorted(topic_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    ]
    subtopic_pills = "\n".join(
        f'<button type="button" class="pill topic-pill" data-topic="{_esc(t)}">{_esc(t)}</button>'
        for t in all_subtopics
    )

    theme_buttons = "\n".join(
        f'<button type="button" class="theme-btn" data-theme="{tid}">{_esc(tlabel)}</button>'
        for tid, tlabel in THEMES
    )

    warnings_html = ""
    if summary.warnings:
        items = "".join(f"<li>{_esc(w)}</li>" for w in summary.warnings)
        warnings_html = f'<div class="notice-banner"><strong>运行提示：</strong><ul>{items}</ul></div>'

    export_records = [
        {
            "id": r.paper.paper_id,
            "title_zh": r.title_zh,
            "title": r.paper.title,
            "journal": r.paper.journal,
            "date": r.paper.publication_date,
            "year": r.paper.publication_year or (r.paper.publication_date[:4] if r.paper.publication_date else ""),
            "authors": r.paper.authors,
            "doi": r.paper.canonical_doi,
            "url": r.paper.best_url,
            "relevance": r.relevance,
            "score": r.score,
            "summary_zh": r.summary_zh,
            "reason_zh": r.reason_zh,
            "abstract_zh": r.abstract_zh,
            "brief_problem": r.brief_problem,
            "brief_method": r.brief_method,
            "brief_findings": r.brief_findings,
            "brief_takeaway": r.brief_takeaway,
            "subtopics": r.subtopics,
        }
        for r in rated_papers
    ]
    export_json = _safe_json_for_script(export_records)

    sections_html = "\n".join(
        [
            _render_section(
                "sec-high",
                "🎯 高相关推荐",
                "直接命中当前研究方向与核心课题，附完整中文摘要译文与结构化文献汇报",
                high_papers,
                collapsed=False,
            ),
            _render_section(
                "sec-medium",
                "✨ 中相关参考",
                "同属大方向，具有理论、机制或方法论启发",
                med_papers,
                collapsed=False,
            ),
            _render_section(
                "sec-low",
                "📂 低相关",
                "同大类但与当前聚焦议题距离较远，默认折叠",
                low_papers,
                collapsed=True,
            ),
            _render_section(
                "sec-off",
                "🗄️ 领域外",
                "偏离当前研究兴趣，已自动折叠以节省注意力",
                off_papers,
                collapsed=True,
            ),
        ]
    )

    mode_badge = (
        f"AI 模型：{_esc(summary.model_name)}"
        if summary.llm_mode == "llm"
        else "离线关键词预览模式（配置 API Key 后开启中文翻译与 AI 深度评级）"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="{_esc(theme)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ScholarMorning 学者早报 · {_esc(summary.date_to)}</title>
<style>
  :root {{
    --bg: #f6f8fc;
    --surface: #ffffff;
    --surface-soft: #f1f5fb;
    --text: #172033;
    --text-muted: #5a667d;
    --border: #e2e8f2;
    --accent: #4338ca;
    --accent-soft: #eef2ff;
    --high-bg: #ecfdf5;
    --high-fg: #047857;
    --med-bg: #eff6ff;
    --med-fg: #1d4ed8;
    --low-bg: #f3f4f6;
    --low-fg: #4b5563;
    --off-bg: #f9fafb;
    --off-fg: #6b7280;
    --reason-bg: #f8fafc;
    --reason-border: #6366f1;
    --shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
    --radius: 14px;
    --font-sans: "PingFang SC", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-heading: "PingFang SC", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }}

  html[data-theme="editorial"] {{
    --bg: #faf6ef;
    --surface: #fffdf9;
    --surface-soft: #f3ece0;
    --text: #221d17;
    --text-muted: #6b5f52;
    --border: #e5dac9;
    --accent: #8c1d40;
    --accent-soft: #f8e8ee;
    --high-bg: #edf5ef;
    --high-fg: #1f5c3a;
    --med-bg: #f8efe4;
    --med-fg: #8c4a14;
    --reason-bg: #f8f3ea;
    --reason-border: #8c1d40;
    --radius: 8px;
    --font-heading: "Songti SC", "Noto Serif SC", Georgia, "Times New Roman", serif;
  }}

  html[data-theme="swiss"] {{
    --bg: #ffffff;
    --surface: #ffffff;
    --surface-soft: #f5f5f5;
    --text: #111111;
    --text-muted: #525252;
    --border: #d4d4d4;
    --accent: #111111;
    --accent-soft: #efefef;
    --high-bg: #111111;
    --high-fg: #ffffff;
    --med-bg: #e5e5e5;
    --med-fg: #111111;
    --reason-bg: #fafafa;
    --reason-border: #111111;
    --shadow: none;
    --radius: 4px;
  }}

  html[data-theme="calm"] {{
    --bg: #f1f4f1;
    --surface: #fafcfa;
    --surface-soft: #e6ede7;
    --text: #1f2d24;
    --text-muted: #55685c;
    --border: #d5e0d7;
    --accent: #2d6a4f;
    --accent-soft: #e3f0e8;
    --high-bg: #dff2e7;
    --high-fg: #1b5e3c;
    --med-bg: #e8eff2;
    --med-fg: #2b5870;
    --reason-bg: #eef4ef;
    --reason-border: #2d6a4f;
    --radius: 12px;
  }}

  html[data-theme="night"] {{
    --bg: #111418;
    --surface: #1a1f26;
    --surface-soft: #232a33;
    --text: #e7edf5;
    --text-muted: #9aa7b8;
    --border: #2c3542;
    --accent: #818cf8;
    --accent-soft: #24294a;
    --high-bg: #133529;
    --high-fg: #6ee7b7;
    --med-bg: #192c47;
    --med-fg: #93c5fd;
    --low-bg: #262c36;
    --low-fg: #cbd5e1;
    --off-bg: #20252d;
    --off-fg: #94a3b8;
    --reason-bg: #202630;
    --reason-border: #818cf8;
    --shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
    --radius: 14px;
  }}

  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: var(--font-sans);
    line-height: 1.65;
    -webkit-font-smoothing: antialiased;
  }}
  a {{ color: var(--accent); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}

  .wrap {{
    max-width: 980px;
    margin: 0 auto;
    padding: 28px 18px 64px;
  }}

  .hero {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 24px 26px;
    box-shadow: var(--shadow);
    margin-bottom: 18px;
  }}
  .hero-top {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    flex-wrap: wrap;
  }}
  .hero h1 {{
    margin: 0 0 6px;
    font-family: var(--font-heading);
    font-size: 1.65rem;
    letter-spacing: -0.01em;
  }}
  .hero-sub {{
    margin: 0;
    color: var(--text-muted);
    font-size: 0.92rem;
  }}

  .stats-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
    gap: 10px;
    margin-top: 18px;
  }}
  .stat-card {{
    background: var(--surface-soft);
    border: 1px solid var(--border);
    border-radius: calc(var(--radius) - 4px);
    padding: 10px 14px;
  }}
  .stat-num {{
    font-size: 1.35rem;
    font-weight: 700;
    line-height: 1.2;
  }}
  .stat-label {{
    font-size: 0.8rem;
    color: var(--text-muted);
    margin-top: 2px;
  }}

  .notice-banner {{
    background: var(--accent-soft);
    border: 1px solid var(--border);
    border-left: 4px solid var(--accent);
    border-radius: calc(var(--radius) - 4px);
    padding: 12px 16px;
    margin-bottom: 18px;
    font-size: 0.9rem;
  }}
  .notice-banner ul {{ margin: 6px 0 0 18px; padding: 0; }}

  .toolbar {{
    position: sticky;
    top: 10px;
    z-index: 20;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 14px 16px;
    box-shadow: var(--shadow);
    margin-bottom: 24px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .toolbar-row {{
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    align-items: center;
  }}
  .search-input {{
    flex: 1 1 240px;
    padding: 9px 13px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg);
    color: var(--text);
    font-size: 0.92rem;
    outline: none;
  }}
  .search-input:focus {{ border-color: var(--accent); }}
  .select-box {{
    padding: 9px 12px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg);
    color: var(--text);
    font-size: 0.88rem;
    max-width: 260px;
  }}
  .pill, .theme-btn, .export-btn {{
    border: 1px solid var(--border);
    background: var(--surface-soft);
    color: var(--text);
    border-radius: 999px;
    padding: 5px 12px;
    font-size: 0.82rem;
    cursor: pointer;
    transition: all 0.15s ease;
  }}
  .pill:hover, .theme-btn:hover, .export-btn:hover {{
    border-color: var(--accent);
  }}
  .pill.active, .theme-btn.active {{
    background: var(--accent);
    color: #ffffff;
    border-color: var(--accent);
  }}
  .export-group {{
    margin-left: auto;
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }}

  .digest-section {{ margin-bottom: 28px; }}
  .section-header {{
    margin-bottom: 12px;
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }}
  .section-header h2 {{
    margin: 0;
    font-family: var(--font-heading);
    font-size: 1.25rem;
  }}
  .section-sub {{
    margin: 0;
    color: var(--text-muted);
    font-size: 0.86rem;
  }}
  .count-pill {{
    display: inline-block;
    font-size: 0.78rem;
    font-weight: 600;
    padding: 1px 9px;
    border-radius: 999px;
    background: var(--surface-soft);
    border: 1px solid var(--border);
    color: var(--text-muted);
    vertical-align: middle;
  }}

  .section-fold {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 14px 18px;
  }}
  .section-fold-summary {{
    cursor: pointer;
    list-style: none;
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .section-fold-summary::-webkit-details-marker {{ display: none; }}
  .section-title {{
    font-family: var(--font-heading);
    font-size: 1.12rem;
    font-weight: 700;
  }}
  .section-fold[open] .section-fold-summary {{
    padding-bottom: 14px;
    margin-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }}

  .card-list {{
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}
  .paper-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 18px 20px;
    box-shadow: var(--shadow);
    transition: opacity 0.2s ease, border-color 0.15s ease;
  }}
  .paper-card.is-read {{ opacity: 0.56; }}
  .paper-card.is-starred {{ border-color: #f59e0b; }}
  .paper-card.hidden {{ display: none; }}

  .card-top {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    margin-bottom: 8px;
  }}
  .tag-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
  }}
  .badge, .tag {{
    font-size: 0.76rem;
    font-weight: 600;
    padding: 2px 9px;
    border-radius: 999px;
  }}
  .badge-high {{ background: var(--high-bg); color: var(--high-fg); }}
  .badge-medium {{ background: var(--med-bg); color: var(--med-fg); }}
  .badge-low {{ background: var(--low-bg); color: var(--low-fg); }}
  .badge-off {{ background: var(--off-bg); color: var(--off-fg); }}
  .tag-topic {{ background: var(--accent-soft); color: var(--accent); }}
  .tag-method {{ background: var(--surface-soft); color: var(--text); border: 1px solid var(--border); }}
  .tag-meta {{ background: transparent; color: var(--text-muted); border: 1px dashed var(--border); font-weight: 500; }}

  .card-controls {{ display: flex; gap: 6px; }}
  .icon-btn {{
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text-muted);
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 0.78rem;
    cursor: pointer;
  }}
  .icon-btn:hover {{ color: var(--text); border-color: var(--accent); }}
  .paper-card.is-starred .btn-star {{
    background: #fef3c7;
    color: #b45309;
    border-color: #f59e0b;
  }}
  .paper-card.is-read .btn-read {{
    background: var(--accent-soft);
    color: var(--accent);
    border-color: var(--accent);
  }}

  .title-zh {{
    margin: 4px 0 4px;
    font-family: var(--font-heading);
    font-size: 1.15rem;
    line-height: 1.45;
  }}
  .title-zh a {{ color: var(--text); }}
  .title-zh a:hover {{ color: var(--accent); }}
  .title-en {{
    font-size: 0.9rem;
    color: var(--text-muted);
    margin-bottom: 8px;
  }}
  .meta-line {{
    font-size: 0.84rem;
    color: var(--text-muted);
    margin-bottom: 10px;
  }}
  .meta-journal {{ font-weight: 600; color: var(--text); }}
  .dot {{ margin: 0 6px; }}

  .reason-box {{
    background: var(--reason-bg);
    border-left: 3px solid var(--reason-border);
    padding: 8px 12px;
    border-radius: 0 8px 8px 0;
    font-size: 0.88rem;
    margin-bottom: 10px;
  }}
  .summary-zh {{
    margin: 0 0 10px;
    font-size: 0.94rem;
  }}
  .abstract-box {{
    margin: 8px 0 10px;
    font-size: 0.86rem;
    color: var(--text-muted);
  }}
  .abstract-box summary {{
    cursor: pointer;
    color: var(--accent);
    font-weight: 500;
  }}
  .brief-card {{
    background: var(--reason-bg);
    border: 1px solid var(--border);
    border-left: 3px solid var(--reason-border);
    border-radius: 10px;
    padding: 12px 14px;
    margin-bottom: 10px;
  }}
  .brief-head {{
    font-size: 0.82rem;
    font-weight: 700;
    color: var(--accent);
    margin-bottom: 8px;
    letter-spacing: 0.02em;
  }}
  .brief-row {{
    display: grid;
    grid-template-columns: 104px 1fr;
    gap: 8px;
    font-size: 0.9rem;
    padding: 4px 0;
    border-top: 1px dashed var(--border);
  }}
  .brief-row:first-of-type {{ border-top: none; padding-top: 0; }}
  .brief-label {{
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
  }}
  .brief-val {{ color: var(--text); line-height: 1.6; }}
  @media (max-width: 640px) {{
    .brief-row {{ grid-template-columns: 1fr; gap: 2px; }}
  }}
  .abstract-zh-box {{
    background: var(--surface-soft);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 11px 14px;
    margin: 8px 0 10px;
  }}
  .abstract-zh-head {{
    font-size: 0.82rem;
    font-weight: 700;
    color: var(--text-muted);
    margin-bottom: 5px;
  }}
  .abstract-zh-text {{
    margin: 0;
    font-size: 0.92rem;
    color: var(--text);
    line-height: 1.72;
  }}
  .abstract-text {{
    margin: 8px 0 0;
    padding: 10px 12px;
    background: var(--surface-soft);
    border-radius: 8px;
    color: var(--text);
    line-height: 1.6;
  }}

  .card-footer {{
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    align-items: center;
    padding-top: 8px;
    border-top: 1px solid var(--border);
  }}
  .action-link {{
    font-size: 0.82rem;
    color: var(--text-muted);
    background: transparent;
    border: none;
    padding: 2px 0;
    cursor: pointer;
    font-family: inherit;
  }}
  .action-link:hover, .primary-link {{ color: var(--accent); font-weight: 500; }}

  .empty-note {{
    padding: 18px;
    text-align: center;
    color: var(--text-muted);
    background: var(--surface);
    border: 1px dashed var(--border);
    border-radius: var(--radius);
  }}

  .page-footer {{
    margin-top: 40px;
    padding-top: 18px;
    border-top: 1px solid var(--border);
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    color: var(--text-muted);
    font-size: 0.82rem;
  }}
  .theme-bar {{ display: flex; gap: 6px; flex-wrap: wrap; }}

  .toast {{
    position: fixed;
    right: 20px;
    bottom: 20px;
    background: var(--text);
    color: var(--bg);
    padding: 10px 16px;
    border-radius: 10px;
    font-size: 0.86rem;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.2s ease;
    z-index: 100;
  }}
  .toast.show {{ opacity: 0.94; }}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div class="hero-top">
      <div>
        <h1>ScholarMorning 学者早报 · 顶刊文献追踪</h1>
        <p class="hero-sub">
          覆盖日期：{_esc(summary.date_from)} 至 {_esc(summary.date_to)}（近 {summary.days_window} 天）
          · 数据来源：OpenAlex（{summary.journals_queried} 本 SSCI Q1 期刊，免邮箱自动拉取）
          · {mode_badge}
        </p>
      </div>
      <div class="theme-bar" aria-label="阅读版式切换">
        {theme_buttons}
      </div>
    </div>

    <div class="stats-grid">
      <div class="stat-card"><div class="stat-num">{summary.high_count}</div><div class="stat-label">🎯 高相关</div></div>
      <div class="stat-card"><div class="stat-num">{summary.medium_count}</div><div class="stat-label">✨ 中相关</div></div>
      <div class="stat-card"><div class="stat-num">{summary.low_count}</div><div class="stat-label">📂 低相关</div></div>
      <div class="stat-card"><div class="stat-num">{summary.off_topic_count}</div><div class="stat-label">🗄️ 领域外</div></div>
      <div class="stat-card"><div class="stat-num">{summary.rated_total}</div><div class="stat-label">本次新论文</div></div>
      <div class="stat-card"><div class="stat-num">{summary.skipped_seen}</div><div class="stat-label">已去重跳过</div></div>
    </div>
  </header>

  {warnings_html}

  <div class="toolbar">
    <div class="toolbar-row">
      <input id="searchInput" class="search-input" type="search" placeholder="搜索中英文标题、作者、期刊、摘要或标签...">
      <select id="journalSelect" class="select-box">
        <option value="">全部期刊（{len(journal_names)} 本有新文）</option>
        {journal_options}
      </select>
    </div>
    <div class="toolbar-row">
      <button type="button" class="pill active" data-state="all">全部 (<span id="visibleCount">{len(rated_papers)}</span>)</button>
      <button type="button" class="pill" data-state="unread">仅未读</button>
      <button type="button" class="pill" data-state="starred">⭐ 仅收藏 (<span id="starCount">0</span>)</button>
      {subtopic_pills}
      <div class="export-group">
        <button type="button" class="export-btn" id="exportMdBtn">导出收藏 Markdown</button>
        <button type="button" class="export-btn" id="exportBibBtn">导出收藏 BibTeX</button>
      </div>
    </div>
  </div>

  <main>
    {sections_html}
  </main>

  <footer class="page-footer">
    <div>生成时间：{_esc(summary.generated_at)} · Crossref 补全摘要 {summary.abstracts_enriched_crossref} 篇 · 单文件离线可读</div>
    <div class="theme-bar">{theme_buttons}</div>
  </footer>
</div>

<div id="toast" class="toast"></div>

<script id="digest-data" type="application/json">{export_json}</script>
<script>
(() => {{
  const PAPERS = JSON.parse(document.getElementById("digest-data").textContent || "[]");
  const BY_ID = Object.fromEntries(PAPERS.map(p => [p.id, p]));
  const KEY_THEME = "q1_digest_theme";
  const KEY_READ = "q1_digest_read_v1";
  const KEY_STAR = "q1_digest_star_v1";

  const loadSet = (k) => {{
    try {{ return new Set(JSON.parse(localStorage.getItem(k) || "[]")); }}
    catch {{ return new Set(); }}
  }};
  const saveSet = (k, s) => {{
    try {{ localStorage.setItem(k, JSON.stringify([...s])); }} catch {{}}
  }};

  const readSet = loadSet(KEY_READ);
  const starSet = loadSet(KEY_STAR);

  const toastEl = document.getElementById("toast");
  let toastTimer = null;
  function showToast(msg) {{
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2200);
  }}

  function applyTheme(t) {{
    document.documentElement.setAttribute("data-theme", t);
    try {{ localStorage.setItem(KEY_THEME, t); }} catch {{}}
    document.querySelectorAll(".theme-btn").forEach(btn => {{
      btn.classList.toggle("active", btn.dataset.theme === t);
    }});
  }}

  const savedTheme = (() => {{ try {{ return localStorage.getItem(KEY_THEME); }} catch {{ return null; }} }})();
  applyTheme(savedTheme || document.documentElement.getAttribute("data-theme") || "fresh");

  document.querySelectorAll(".theme-btn").forEach(btn => {{
    btn.addEventListener("click", () => applyTheme(btn.dataset.theme));
  }});

  const cards = [...document.querySelectorAll(".paper-card")];
  function syncCardStates() {{
    let starsInPage = 0;
    cards.forEach(card => {{
      const id = card.dataset.id;
      const isRead = readSet.has(id);
      const isStar = starSet.has(id);
      card.classList.toggle("is-read", isRead);
      card.classList.toggle("is-starred", isStar);
      const starBtn = card.querySelector(".btn-star");
      if (starBtn) starBtn.textContent = isStar ? "★ 已收藏" : "☆ 收藏";
      if (isStar) starsInPage++;
    }});
    const sc = document.getElementById("starCount");
    if (sc) sc.textContent = String(starsInPage);
  }}

  let stateFilter = "all";
  let topicFilter = "";

  function applyFilters() {{
    const q = (document.getElementById("searchInput").value || "").trim().toLowerCase();
    const journal = document.getElementById("journalSelect").value || "";
    let visible = 0;

    cards.forEach(card => {{
      const id = card.dataset.id;
      let ok = true;
      if (q && !(card.dataset.search || "").includes(q)) ok = false;
      if (ok && journal && card.dataset.journal !== journal) ok = false;
      if (ok && stateFilter === "unread" && readSet.has(id)) ok = false;
      if (ok && stateFilter === "starred" && !starSet.has(id)) ok = false;
      if (ok && topicFilter) {{
        const topics = (card.dataset.topics || "").split("|");
        if (!topics.includes(topicFilter)) ok = false;
      }}
      card.classList.toggle("hidden", !ok);
      if (ok) visible++;
    }});
    document.getElementById("visibleCount").textContent = String(visible);
  }}

  document.getElementById("searchInput").addEventListener("input", applyFilters);
  document.getElementById("journalSelect").addEventListener("change", applyFilters);

  document.querySelectorAll(".pill[data-state]").forEach(btn => {{
    btn.addEventListener("click", () => {{
      stateFilter = btn.dataset.state;
      document.querySelectorAll(".pill[data-state]").forEach(b => b.classList.toggle("active", b === btn));
      applyFilters();
    }});
  }});

  document.querySelectorAll(".topic-pill").forEach(btn => {{
    btn.addEventListener("click", () => {{
      const t = btn.dataset.topic;
      topicFilter = topicFilter === t ? "" : t;
      document.querySelectorAll(".topic-pill").forEach(b => b.classList.toggle("active", b.dataset.topic === topicFilter));
      applyFilters();
    }});
  }});

  function formatApa(p) {{
    const authors = (p.authors && p.authors.length) ? p.authors.slice(0, 6).join(", ") : "Unknown";
    const year = p.year || "n.d.";
    const doiPart = p.doi ? ` https://doi.org/${{p.doi}}` : ` ${{p.url}}`;
    return `${{authors}} (${{year}}). ${{p.title}}. ${{p.journal}}.${{doiPart}}`;
  }}

  function toBibtex(p) {{
    const firstAuthor = ((p.authors && p.authors[0]) || "paper").split(/\\s+/).pop().replace(/[^a-zA-Z0-9]/g, "") || "paper";
    const year = p.year || "2026";
    const key = `${{firstAuthor}}${{year}}_${{p.id.slice(-4)}}`;
    const authors = (p.authors || []).join(" and ");
    return [
      `@article{{${{key}},`,
      `  title = {{{{${{p.title || ""}}}}}},`,
      `  author = {{{{${{authors}}}}}},`,
      `  journal = {{{{${{p.journal || ""}}}}}},`,
      `  year = {{{{${{year}}}}}},`,
      `  doi = {{{{${{p.doi || ""}}}}}},`,
      `  url = {{{{${{p.url || ""}}}}}}`,
      `}}`
    ].join("\\n");
  }}

  function downloadText(filename, content) {{
    const blob = new Blob([content], {{ type: "text/plain;charset=utf-8" }});
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 500);
  }}

  document.addEventListener("click", (e) => {{
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const id = btn.dataset.id;
    if (action === "star") {{
      if (starSet.has(id)) starSet.delete(id); else starSet.add(id);
      saveSet(KEY_STAR, starSet);
      syncCardStates();
      applyFilters();
    }} else if (action === "read") {{
      if (readSet.has(id)) readSet.delete(id); else readSet.add(id);
      saveSet(KEY_READ, readSet);
      syncCardStates();
      applyFilters();
    }} else if (action === "apa") {{
      const p = BY_ID[id];
      if (!p) return;
      const apa = formatApa(p);
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(apa).then(() => showToast("已复制 APA 引用"));
      }} else {{
        showToast(apa);
      }}
    }}
  }});

  document.getElementById("exportMdBtn").addEventListener("click", () => {{
    const starred = PAPERS.filter(p => starSet.has(p.id));
    if (!starred.length) {{ showToast("还没有收藏论文，请先点击卡片右上角 ☆ 收藏"); return; }}
    const lines = [`# 收藏论文清单（共 ${{starred.length}} 篇）`, ""];
    starred.forEach((p, idx) => {{
      lines.push(`## ${{idx + 1}}. ${{p.title_zh}}`);
      lines.push(`- **英文原题**：${{p.title}}`);
      lines.push(`- **期刊与日期**：${{p.journal}}（${{p.date}}）`);
      lines.push(`- **作者**：${{(p.authors || []).join(", ")}}`);
      lines.push(`- **链接**：${{p.url}}`);
      if (p.brief_problem) lines.push(`- **研究问题**：${{p.brief_problem}}`);
      if (p.brief_method) lines.push(`- **样本与方法**：${{p.brief_method}}`);
      if (p.brief_findings) lines.push(`- **核心发现**：${{p.brief_findings}}`);
      if (p.brief_takeaway) lines.push(`- **对我的启发**：${{p.brief_takeaway}}`);
      if (p.abstract_zh) lines.push(`- **完整中文摘要**：${{p.abstract_zh}}`);
      else if (p.summary_zh) lines.push(`- **中文概述**：${{p.summary_zh}}`);
      lines.push("");
    }});
    downloadText("starred-papers.md", lines.join("\\n"));
    showToast(`已导出 ${{starred.length}} 篇收藏为 Markdown`);
  }});

  document.getElementById("exportBibBtn").addEventListener("click", () => {{
    const starred = PAPERS.filter(p => starSet.has(p.id));
    if (!starred.length) {{ showToast("还没有收藏论文，请先点击卡片右上角 ☆ 收藏"); return; }}
    const bib = starred.map(toBibtex).join("\\n\\n");
    downloadText("starred-papers.bib", bib);
    showToast(`已导出 ${{starred.length}} 篇收藏为 BibTeX`);
  }});

  syncCardStates();
  applyFilters();
}})();
</script>
</body>
</html>
"""


def render_markdown_digest(
    rated_papers: Iterable[RatedPaper],
    summary: DigestRunSummary,
) -> str:
    """Render an optional clean Markdown copy of the digest."""
    items = list(rated_papers)
    lines = [
        f"# Q1 学术日报（{summary.date_from} 至 {summary.date_to}）",
        "",
        f"- 覆盖期刊：{summary.journals_queried} 本 SSCI Q1 期刊",
        f"- 本次新论文：{summary.rated_total} 篇（高相关 {summary.high_count} · 中相关 {summary.medium_count} · 低相关 {summary.low_count} · 领域外 {summary.off_topic_count}）",
        "",
    ]

    groups = [
        ("high", "## 🎯 高相关推荐"),
        ("medium", "## ✨ 中相关参考"),
        ("low", "## 📂 低相关"),
        ("off_topic", "## 🗄️ 领域外"),
    ]
    for level, heading in groups:
        sub = [r for r in items if r.relevance == level]
        if not sub:
            continue
        lines.append(heading)
        lines.append("")
        for idx, r in enumerate(sub, start=1):
            p = r.paper
            lines.append(f"### {idx}. {r.title_zh}")
            if r.title_zh.strip().lower() != p.title.strip().lower():
                lines.append(f"- 英文原题：{p.title}")
            lines.append(
                f"- 期刊与日期：**{p.journal}** ({p.publication_date}) · 相关度：{r.score}"
            )
            lines.append(f"- 作者：{_format_authors(p.authors)}")
            lines.append(f"- 链接：{p.best_url}")
            if r.brief_problem:
                lines.append(f"- **研究问题**：{r.brief_problem}")
            if r.brief_method:
                lines.append(f"- **样本与方法**：{r.brief_method}")
            if r.brief_findings:
                lines.append(f"- **核心发现**：{r.brief_findings}")
            if r.brief_takeaway:
                lines.append(f"- **对我的启发**：{r.brief_takeaway}")
            if r.abstract_zh:
                lines.append(f"- **完整中文摘要**：{r.abstract_zh}")
            else:
                if r.reason_zh:
                    lines.append(f"- 推荐理由：{r.reason_zh}")
                if r.summary_zh:
                    lines.append(f"- 中文概述：{r.summary_zh}")
            lines.append("")
    return "\n".join(lines)
