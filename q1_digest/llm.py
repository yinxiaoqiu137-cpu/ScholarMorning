"""AI relevance rating & Chinese translation (DeepSeek / OpenAI-compatible)
plus an offline bilingual keyword heuristic fallback for key-free previewing."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from .config import LLMConfig
from .http_client import HttpClient
from .models import Paper, RatedPaper
from .storage import DigestStore

VALID_RELEVANCE = {"high", "medium", "low", "off_topic"}

SYSTEM_PROMPT = """你是一位精通社会科学与跨学科研究的资深学术助手。
你的任务是严格根据用户提供的研究兴趣，对一批英文 SSCI/SCI Q1 期刊论文进行相关性评级、中文标题翻译和精炼中文概述。

评级标准（必须严格区分，避免全部给高相关）：
- "high" (80-100分)：直接命中用户在研究兴趣中明确写出的核心课题、关键变量或重点关注方向，具有高度直接参考价值。
- "medium" (55-79分)：属于用户学科大方向内，虽未直接命中核心课题，但具有明显的理论启发、机制参考或方法论借鉴价值。
- "low" (25-54分)：同属宽泛的社科/交叉学科大类，但与用户当前聚焦的研究问题距离较远。
- "off_topic" (0-24分)：明显偏离用户研究兴趣，或命中用户明确标注需降低优先级/领域外的方向。

请严格返回 JSON 对象，不要包含任何多余解释文字，结构如下：
{
  "items": [
    {
      "idx": 1,
      "paper_id": "原样返回的论文ID",
      "relevance": "high | medium | low | off_topic",
      "score": 88,
      "title_zh": "准确、符合中文学术表达习惯的简体中文标题",
      "summary_zh": "2-4句简体中文精炼概述：完整覆盖研究问题、样本/方法（如有）与核心发现，切勿半途截断；如果原文缺少摘要，请基于标题如实说明并简要概括主题，切勿编造实验数据。",
      "reason_zh": "1句简短中文理由，说明为何评为此级别以及与用户课题的关联。",
      "subtopics": ["结合用户研究兴趣与论文主题，提炼0-2个2-4字中文子方向标签，例如：数字行为、公共政策、理论机制、方法参考等"],
      "method_tag": "如能从标题/摘要识别方法，填简短标签如：纵向追踪 / 实验法 / 田野实验 / 因果推断 / 问卷调查 / 元分析 / 经验取样 / 质性研究 / 理论综述；无法判断则留空字符串"
    }
  ]
}"""


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
        if isinstance(obj, list):
            return {"items": obj}
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return json.loads(cleaned[start : end + 1])
    raise ValueError(f"无法从模型返回中解析 JSON：{cleaned[:240]}")


def _normalize_relevance(raw: str, score: int) -> str:
    val = (raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if val in VALID_RELEVANCE:
        return val
    if score >= 80:
        return "high"
    if score >= 55:
        return "medium"
    if score >= 25:
        return "low"
    return "off_topic"


def _build_batch_prompt(
    papers: list[Paper],
    interests_text: str,
    abstract_max_chars: int,
) -> str:
    payload = []
    for idx, p in enumerate(papers, start=1):
        abs_text = (p.abstract or "").strip()
        if len(abs_text) > abstract_max_chars:
            abs_text = abs_text[:abstract_max_chars].rstrip() + "..."
        payload.append(
            {
                "idx": idx,
                "paper_id": p.paper_id,
                "journal": p.journal,
                "publication_date": p.publication_date,
                "title": p.title,
                "keywords": p.keywords[:5],
                "abstract": abs_text if abs_text else "(暂无摘要，请仅依据标题与关键词判断，切勿臆造具体数据)",
            }
        )
    return (
        "【用户研究兴趣】\n"
        f"{interests_text}\n\n"
        f"【待评级论文列表（共 {len(papers)} 篇，JSON）】\n"
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
        f"请严格逐篇输出全部 {len(papers)} 篇论文的评级与中文翻译，不要遗漏任何一篇，确保返回的 items 包含全部 idx（1~{len(papers)}）和 paper_id。"
    )


def _request_llm_items(
    papers: list[Paper],
    interests_text: str,
    llm_cfg: LLMConfig,
    http: HttpClient,
) -> list[dict[str, Any]]:
    url = f"{llm_cfg.base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {llm_cfg.api_key}"}
    body: dict[str, Any] = {
        "model": llm_cfg.model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _build_batch_prompt(
                    papers, interests_text, llm_cfg.abstract_max_chars
                ),
            },
        ],
        "response_format": {"type": "json_object"},
    }
    if llm_cfg.extra_body:
        body.update(llm_cfg.extra_body)

    try:
        resp = http.post_json(
            url, body, headers=headers, timeout=float(llm_cfg.timeout_seconds)
        )
    except Exception:
        # Some OpenAI-compatible endpoints reject response_format; retry once without it
        body.pop("response_format", None)
        resp = http.post_json(
            url, body, headers=headers, timeout=float(llm_cfg.timeout_seconds)
        )

    choices = resp.get("choices") or []
    if not choices:
        raise RuntimeError(f"LLM 返回为空：{resp}")
    content = str((choices[0].get("message") or {}).get("content") or "")
    parsed = _extract_json_object(content)
    raw_items = parsed.get("items") or []
    return [it for it in raw_items if isinstance(it, dict)]


def _match_items_to_papers(
    papers: list[Paper],
    items: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Match LLM output dicts back to papers by exact paper_id, digits-only id, or 1-based idx."""
    by_exact: dict[str, dict[str, Any]] = {}
    by_digits: dict[str, dict[str, Any]] = {}
    by_idx: dict[int, dict[str, Any]] = {}

    for item in items:
        pid = str(item.get("paper_id") or "").strip()
        if pid:
            by_exact[pid] = item
            digits = "".join(ch for ch in pid if ch.isdigit())
            if digits:
                by_digits[digits] = item
        raw_idx = item.get("idx")
        if raw_idx is not None:
            try:
                by_idx[int(raw_idx)] = item
            except (TypeError, ValueError):
                pass

    matched: dict[str, dict[str, Any]] = {}
    for idx, paper in enumerate(papers, start=1):
        digits = "".join(ch for ch in paper.paper_id if ch.isdigit())
        hit = (
            by_exact.get(paper.paper_id)
            or (by_digits.get(digits) if digits else None)
            or by_idx.get(idx)
        )
        if hit and str(hit.get("summary_zh") or "").strip():
            matched[paper.paper_id] = hit
    return matched


def _item_to_rated(paper: Paper, item: dict[str, Any]) -> RatedPaper:
    raw_score = item.get("score", 40)
    try:
        score = max(0, min(100, int(raw_score)))
    except (TypeError, ValueError):
        score = 40
    rel = _normalize_relevance(str(item.get("relevance", "")), score)
    subtopics = [
        str(tag).strip()
        for tag in (item.get("subtopics") or [])
        if str(tag).strip()
    ][:3]
    return RatedPaper(
        paper=paper,
        relevance=rel,
        score=score,
        title_zh=str(item.get("title_zh") or paper.title).strip(),
        summary_zh=str(item.get("summary_zh") or "").strip(),
        reason_zh=str(item.get("reason_zh") or "").strip(),
        subtopics=subtopics,
        method_tag=str(item.get("method_tag") or "").strip(),
        rating_source="llm",
    )


def _call_llm_batch(
    papers: list[Paper],
    interests_text: str,
    llm_cfg: LLMConfig,
    http: HttpClient,
) -> list[RatedPaper]:
    items = _request_llm_items(papers, interests_text, llm_cfg, http)
    matched = _match_items_to_papers(papers, items)

    # Automatically retry any papers omitted or returned with empty summaries
    missing = [p for p in papers if p.paper_id not in matched]
    if missing:
        try:
            retry_items = _request_llm_items(missing, interests_text, llm_cfg, http)
            matched.update(_match_items_to_papers(missing, retry_items))
        except Exception:
            pass

    # Final single-paper rescue if any item still missed
    still_missing = [p for p in papers if p.paper_id not in matched]
    for single in still_missing:
        try:
            one_items = _request_llm_items([single], interests_text, llm_cfg, http)
            matched.update(_match_items_to_papers([single], one_items))
        except Exception:
            pass

    results: list[RatedPaper] = []
    for paper in papers:
        item = matched.get(paper.paper_id)
        if item:
            results.append(_item_to_rated(paper, item))
        else:
            results.append(heuristic_rate_paper(paper))
    return results


DEEP_BRIEF_SYSTEM_PROMPT = """你是一位严谨的学术文献精读与翻译专家，服务于社会科学与跨学科研究者。
请针对用户给定的单篇英文 SSCI/SCI Q1 论文，输出【完整简体中文摘要译文】和【结构化文献汇报】。

严格要求：
1. **完整逐句翻译英文摘要（abstract_zh）**：
   - 如果输入提供了英文原始摘要，必须将整段英文摘要**完整、准确、忠实地逐句翻译为流畅的学术简体中文**，绝对不能偷懒缩写成一两句话，也不要漏掉样本量、实验条件、关键变量、统计发现与研究结论。
   - 如果输入标注“暂无原始摘要”：若当前开启了联网搜索，请检索与该论文精确标题和 DOI 完全一致的公开摘要后再完整翻译；若无法核验到该论文的真实原文摘要，请将 `abstract_zh` 留空字符串 `""`，绝不编造任何样本量或实证数据。
2. **结构化文献汇报（4 个字段，简洁清晰、信息密度高）**：
   - `brief_problem`：研究问题与理论空白（1-2 句）
   - `brief_method`：研究对象、样本量、研究设计与分析方法（若原文无摘要且未查到，请如实写“原文暂未公开摘要，需点击原文链接查看具体方法”）
   - `brief_findings`：主要实证结果、关键效应与作用机制（2-3 句；无摘要时仅基于标题谨慎概括研究议题，切勿臆造结果）
   - `brief_takeaway`：结合用户提供的研究兴趣，说明该论文对用户课题的具体参考价值与启发（1-2 句）

请严格返回如下 JSON 对象，不要包含任何多余文字：
{
  "title_zh": "更精准的简体中文学术标题",
  "abstract_zh": "完整的简体中文摘要译文（无真实原摘要时留空字符串）",
  "brief_problem": "研究问题...",
  "brief_method": "样本与方法...",
  "brief_findings": "核心发现...",
  "brief_takeaway": "对你的启发..."
}"""


def _call_deep_brief_single(
    rp: RatedPaper,
    interests_text: str,
    llm_cfg: LLMConfig,
    http: HttpClient,
) -> RatedPaper:
    """Stage-2 deep structured literature brief + full faithful Chinese abstract translation."""
    p = rp.paper
    has_abs = bool((p.abstract or "").strip())
    abs_block = (
        p.abstract.strip()
        if has_abs
        else "(暂无原始摘要。若当前允许联网搜索，请严格按精确标题与 DOI 检索官方摘要；如检索不到，请勿编造数据并将 abstract_zh 留空。)"
    )

    user_prompt = (
        f"【用户研究兴趣】\n{interests_text}\n\n"
        f"【论文信息】\n"
        f"- 期刊：{p.journal}\n"
        f"- 日期：{p.publication_date}\n"
        f"- DOI：{p.canonical_doi or '无'}\n"
        f"- 英文标题：{p.title}\n"
        f"- 关键词：{', '.join(p.keywords[:6]) if p.keywords else '无'}\n"
        f"- 英文原始摘要：\n{abs_block}\n\n"
        "请输出完整中文摘要译文（如有原摘要，务必完整逐句翻译，不要删减）和 4 项结构化文献汇报 JSON。"
    )

    url = f"{llm_cfg.base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {llm_cfg.api_key}"}
    body: dict[str, Any] = {
        "model": llm_cfg.model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": DEEP_BRIEF_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    if llm_cfg.extra_body:
        body.update(llm_cfg.extra_body)

    # Enable Qwen web search ONLY when abstract is missing and fallback is enabled
    used_search = False
    if (not has_abs) and llm_cfg.enable_search_fallback and llm_cfg.preset == "qwen":
        body["enable_search"] = True
        used_search = True

    try:
        resp = http.post_json(
            url, body, headers=headers, timeout=float(llm_cfg.timeout_seconds)
        )
    except Exception:
        body.pop("enable_search", None)
        body.pop("response_format", None)
        used_search = False
        resp = http.post_json(
            url, body, headers=headers, timeout=float(llm_cfg.timeout_seconds)
        )

    choices = resp.get("choices") or []
    if not choices:
        return rp
    content = str((choices[0].get("message") or {}).get("content") or "")
    parsed = _extract_json_object(content)

    title_zh = str(parsed.get("title_zh") or "").strip()
    if title_zh:
        rp.title_zh = title_zh
    abstract_zh = str(parsed.get("abstract_zh") or "").strip()
    if abstract_zh:
        rp.abstract_zh = abstract_zh
        if not has_abs and used_search:
            p.abstract_source = "web_search"
    rp.brief_problem = str(parsed.get("brief_problem") or "").strip()
    rp.brief_method = str(parsed.get("brief_method") or "").strip()
    rp.brief_findings = str(parsed.get("brief_findings") or "").strip()
    rp.brief_takeaway = str(parsed.get("brief_takeaway") or "").strip()
    return rp


# ── Offline heuristic fallback (works with zero API key for previewing) ─────

_DIGITAL_TERMS = (
    "digital", "online", "internet", "social media", "algorithm", "artificial intelligence",
    "ai ", "platform", "technology", "data", "media", "automation",
)
_SOCIAL_TERMS = (
    "social", "society", "public", "community", "inequality", "network", "trust",
    "institution", "culture", "group", "collective", "household", "education",
)
_POLICY_TERMS = (
    "policy", "governance", "regulation", "welfare", "intervention", "reform",
    "program", "health", "economic", "labor", "income", "inequality",
)
_BEHAVIOR_TERMS = (
    "behavior", "behaviour", "decision", "attitude", "well-being", "wellbeing",
    "cognition", "perception", "motivation", "norm", "trust", "choice", "psychological",
)
_METHOD_HINTS = (
    ("meta-analysis", "元分析"),
    ("systematic review", "系统综述"),
    ("longitudinal", "纵向追踪"),
    ("cross-lagged", "纵向追踪"),
    ("difference-in-differences", "因果推断"),
    ("instrumental variable", "因果推断"),
    ("regression discontinuity", "因果推断"),
    ("experience sampling", "经验取样"),
    ("daily diary", "日记法"),
    ("field experiment", "田野实验"),
    ("experiment", "实验法"),
    ("randomized", "随机实验"),
    ("qualitative", "质性研究"),
    ("interview", "质性研究"),
    ("survey", "问卷调查"),
)


def heuristic_rate_paper(paper: Paper) -> RatedPaper:
    """Fast local keyword rater used when --no-llm is set or API key is empty."""
    blob = f"{paper.title} {' '.join(paper.keywords)} {paper.abstract}".lower()

    has_digital = any(t in blob for t in _DIGITAL_TERMS)
    has_social = any(t in blob for t in _SOCIAL_TERMS)
    has_policy = any(t in blob for t in _POLICY_TERMS)
    has_behavior = any(t in blob for t in _BEHAVIOR_TERMS)

    subtopics: list[str] = []
    if has_digital:
        subtopics.append("数字技术")
    if has_policy:
        subtopics.append("公共政策")
    if has_behavior:
        subtopics.append("行为心理")
    if has_social and len(subtopics) < 2:
        subtopics.append("社会变迁")

    method_tag = ""
    for kw, zh in _METHOD_HINTS:
        if kw in blob:
            method_tag = zh
            break

    hits = sum([has_digital, has_social, has_policy, has_behavior])
    score = min(96, 18 + hits * 20 + (8 if method_tag else 0))

    if hits >= 3:
        relevance = "high"
        score = max(score, 82)
    elif hits == 2:
        relevance = "medium"
        score = max(58, min(score, 78))
    elif hits == 1:
        relevance = "low"
        score = max(30, min(score, 52))
    else:
        relevance = "off_topic"
        score = min(score, 22)

    reason_zh = (
        f"【离线预览模式】命中关键词维度（{'、'.join(subtopics)}）。配置 AI API Key 后将生成完整中文翻译与结构化文献汇报。"
        if subtopics
        else "【离线预览模式】未命中默认社科示例关键词，暂归为领域外。"
    )
    summary_zh = (
        "当前为离线关键词预览模式（未调用大模型翻译）。配置 .env 中的 API Key 后，这里会显示完整中文摘要译文与结构化文献汇报。"
    )

    return RatedPaper(
        paper=paper,
        relevance=relevance,
        score=score,
        title_zh=paper.title,
        summary_zh=summary_zh,
        reason_zh=reason_zh,
        subtopics=subtopics[:2],
        method_tag=method_tag,
        rating_source="heuristic",
    )


def rate_papers(
    papers: list[Paper],
    *,
    interests_text: str,
    interests_hash: str,
    llm_cfg: LLMConfig,
    http: HttpClient,
    store: DigestStore,
    use_llm: bool = True,
    on_progress: Callable[[str], None] | None = None,
) -> tuple[list[RatedPaper], list[str]]:
    """Rate and translate all papers using cache + concurrent LLM batches."""
    if not papers:
        return [], []

    warnings: list[str] = []
    if not use_llm or not llm_cfg.api_key:
        if use_llm and not llm_cfg.api_key:
            warnings.append(
                f"未检测到环境变量 {llm_cfg.api_key_env}，已自动切换为【离线关键词预览模式】。在 .env 中填入 API Key 后即可启用中文翻译与 AI 深度评级。"
            )
        rated = [heuristic_rate_paper(p) for p in papers]
        return _sort_rated(rated), warnings

    cached_results: dict[str, RatedPaper] = {}
    to_rate: list[Paper] = []

    for p in papers:
        hit = store.get_cached_rating(
            p, interests_hash=interests_hash, model_name=llm_cfg.model
        )
        if hit:
            cached_results[p.paper_id] = hit
        else:
            to_rate.append(p)

    if on_progress and cached_results:
        on_progress(f"已从本地缓存复用 {len(cached_results)} 篇评级结果，待调用 AI 评级 {len(to_rate)} 篇。")

    batches = [
        to_rate[i : i + llm_cfg.batch_size]
        for i in range(0, len(to_rate), llm_cfg.batch_size)
    ]

    newly_rated: list[RatedPaper] = []
    if batches:
        completed = 0
        with ThreadPoolExecutor(max_workers=llm_cfg.max_workers) as pool:
            future_map = {
                pool.submit(_call_llm_batch, batch, interests_text, llm_cfg, http): idx
                for idx, batch in enumerate(batches, start=1)
            }
            for fut in as_completed(future_map):
                batch_idx = future_map[fut]
                batch_papers = batches[batch_idx - 1]
                completed += 1
                try:
                    batch_res = fut.result()
                    newly_rated.extend(batch_res)
                    store.put_cached_ratings(
                        batch_res,
                        interests_hash=interests_hash,
                        model_name=llm_cfg.model,
                    )
                except Exception as exc:
                    warnings.append(
                        f"AI 评级第 {batch_idx} 批失败（已降级为本地关键词评级）：{exc}"
                    )
                    newly_rated.extend(heuristic_rate_paper(p) for p in batch_papers)
                if on_progress:
                    on_progress(f"AI 评级进度：{completed}/{len(batches)} 批完成")

    all_by_id = {**cached_results, **{rp.paper.paper_id: rp for rp in newly_rated}}
    ordered = [all_by_id[p.paper_id] for p in papers if p.paper_id in all_by_id]

    # Stage 2: Full Chinese abstract translation + structured literature brief for priority tiers
    target_levels = set(llm_cfg.deep_brief_levels or [])
    need_deep = [
        rp
        for rp in ordered
        if rp.relevance in target_levels
        and rp.rating_source in {"llm", "cache"}
        and (
            not rp.has_structured_brief
            or (bool(rp.paper.abstract.strip()) and not rp.abstract_zh.strip())
        )
    ]
    if need_deep:
        if on_progress:
            on_progress(
                f"正在为 {len(need_deep)} 篇重点论文生成【完整中文摘要译文 + 结构化文献汇报】..."
            )
        deep_done = 0
        updated_deep: list[RatedPaper] = []
        with ThreadPoolExecutor(max_workers=llm_cfg.max_workers) as pool:
            futs = {
                pool.submit(_call_deep_brief_single, rp, interests_text, llm_cfg, http): rp
                for rp in need_deep
            }
            for fut in as_completed(futs):
                orig = futs[fut]
                deep_done += 1
                try:
                    enriched_rp = fut.result()
                    updated_deep.append(enriched_rp)
                except Exception as exc:
                    warnings.append(
                        f"论文《{orig.title_zh[:30]}》精读翻译失败（已保留基础概述）：{exc}"
                    )
                if on_progress and (deep_done == len(need_deep) or deep_done % 4 == 0):
                    on_progress(f"深度精读进度：{deep_done}/{len(need_deep)} 篇完成")
        if updated_deep:
            store.put_cached_ratings(
                updated_deep,
                interests_hash=interests_hash,
                model_name=llm_cfg.model,
            )

    return _sort_rated(ordered), warnings


def _sort_rated(items: list[RatedPaper]) -> list[RatedPaper]:
    rank_order = {"high": 0, "medium": 1, "low": 2, "off_topic": 3}
    return sorted(
        items,
        key=lambda r: (
            rank_order.get(r.relevance, 9),
            -r.score,
            r.paper.publication_date or "",
        ),
        reverse=False,
    )
