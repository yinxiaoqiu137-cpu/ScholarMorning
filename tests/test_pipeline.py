"""Offline unit tests for ScholarMorning."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from q1_digest.config import LLMConfig, load_app_config, load_journals
from q1_digest.emailer import build_email_html
from q1_digest.html_renderer import render_html_digest, render_markdown_digest
from q1_digest.llm import _call_llm_batch, _extract_json_object, heuristic_rate_paper
from q1_digest.models import DigestRunSummary, Paper
from q1_digest.openalex import clean_jats_abstract, reconstruct_abstract
from q1_digest.storage import DigestStore


class TestScholarMorningPipeline(unittest.TestCase):
    def test_load_project_config_and_journals(self) -> None:
        root = Path(__file__).resolve().parent.parent
        public_journals = load_journals(root / "journals.toml")
        self.assertGreaterEqual(len(public_journals), 8)
        self.assertTrue(all(j.issn_l for j in public_journals))
        self.assertTrue(all(j.openalex_id.startswith("S") for j in public_journals))

        cfg = load_app_config(root)
        self.assertGreaterEqual(len(cfg.journals), 8)
        self.assertTrue(bool(cfg.interests_text))

    def test_reconstruct_abstract_and_jats_cleaning(self) -> None:
        inv = {
            "Abstract:": [0],
            "Digital": [1],
            "platforms": [2],
            "and": [3],
            "public": [4],
            "trust": [5],
            "across": [6],
            "societies.": [7],
        }
        text = reconstruct_abstract(inv)
        self.assertEqual(text, "Digital platforms and public trust across societies.")

        jats = "<jats:title>Abstract</jats:title><jats:p>Policy evaluation &amp; longitudinal&ndash;panel evidence.</jats:p>"
        self.assertEqual(clean_jats_abstract(jats), "Policy evaluation & longitudinal–panel evidence.")

    def test_extract_json_object_from_fenced_response(self) -> None:
        raw = '```json\n{"items": [{"paper_id": "W1", "relevance": "high", "score": 92}]}\n```'
        parsed = _extract_json_object(raw)
        self.assertEqual(parsed["items"][0]["paper_id"], "W1")

    def test_llm_batch_retries_missing_paper(self) -> None:
        class FakeHttp:
            def __init__(self) -> None:
                self.calls = 0

            def post_json(self, url, payload, headers=None, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    content = (
                        '{"items": [{"idx": 1, "paper_id": "W1", "relevance": "high", '
                        '"score": 90, "title_zh": "论文一", "summary_zh": "第一篇中文概述。", '
                        '"reason_zh": "高度相关。", "subtopics": ["数字技术"], "method_tag": "实验法"}]}'
                    )
                else:
                    content = (
                        '{"items": [{"idx": 1, "paper_id": "W2", "relevance": "medium", '
                        '"score": 70, "title_zh": "论文二", "summary_zh": "第二篇中文概述。", '
                        '"reason_zh": "中度相关。", "subtopics": ["公共政策"], "method_tag": "问卷调查"}]}'
                    )
                return {"choices": [{"message": {"content": content}}]}

        p1 = Paper(paper_id="W1", title="Paper One", journal="Nature Human Behaviour")
        p2 = Paper(paper_id="W2", title="Paper Two", journal="American Sociological Review")
        cfg = LLMConfig(api_key="test-key", model="qwen3.7-flash")
        http = FakeHttp()
        rated = _call_llm_batch([p1, p2], "研究兴趣", cfg, http)  # type: ignore[arg-type]
        self.assertEqual(http.calls, 2)
        self.assertEqual([r.rating_source for r in rated], ["llm", "llm"])
        self.assertEqual(rated[1].title_zh, "论文二")

    def test_heuristic_rating_separates_relevant_vs_off_topic(self) -> None:
        relevant = Paper(
            paper_id="W100",
            title="Algorithmic governance, public policy, and social trust: A longitudinal study",
            journal="Nature Human Behaviour",
            publication_date="2026-11-20",
            abstract="This longitudinal study examines digital platforms, policy intervention, and human behavior across societies.",
        )
        off_topic = Paper(
            paper_id="W200",
            title="Crystallographic structure of rare-earth alloys under extreme pressure",
            journal="Journal of Solid State Physics",
            publication_date="2026-11-20",
            abstract="X-ray diffraction measurements of lattice parameters at 40 GPa.",
        )
        r_high = heuristic_rate_paper(relevant)
        r_off = heuristic_rate_paper(off_topic)
        self.assertEqual(r_high.relevance, "high")
        self.assertEqual(r_high.method_tag, "纵向追踪")
        self.assertIn("数字技术", r_high.subtopics)
        self.assertEqual(r_off.relevance, "off_topic")

    def test_storage_dedup_and_rating_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = DigestStore(Path(tmp) / "test.sqlite3")
            p1 = Paper(
                paper_id="W1",
                title="Institutional Trust in the Digital Era",
                journal="American Sociological Review",
                doi="https://doi.org/10.1000/test1",
            )
            p1_dup = Paper(
                paper_id="W2",
                title="Institutional trust in the digital era!",
                journal="American Sociological Review",
                doi="10.1000/test1",
            )
            unseen, skipped = store.filter_unseen([p1, p1_dup])
            self.assertEqual(len(unseen), 1)
            self.assertEqual(skipped, 1)

            store.mark_seen(unseen)
            unseen2, skipped2 = store.filter_unseen([p1])
            self.assertEqual(len(unseen2), 0)
            self.assertEqual(skipped2, 1)

            rated = heuristic_rate_paper(p1)
            rated.rating_source = "llm"
            store.put_cached_ratings([rated], interests_hash="abc", model_name="qwen3.7-flash")
            hit = store.get_cached_rating(p1, interests_hash="abc", model_name="qwen3.7-flash")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit.rating_source, "cache")

    def test_html_and_markdown_rendering(self) -> None:
        paper = Paper(
            paper_id="W999",
            title="Digital platforms, policy design, and public trust</script>",
            journal="Nature Human Behaviour",
            publication_date="2026-11-25",
            publication_year=2026,
            doi="https://doi.org/10.1038/s41562-026-0001",
            authors=["Alice Zhang", "Bob Li"],
            abstract="Examining digital governance, social behavior, and institutional trust.",
            abstract_source="openalex",
        )
        rp = heuristic_rate_paper(paper)
        rp.brief_problem = "探讨数字治理机制与公众制度信任的关系。"
        rp.brief_method = "采用跨国面板追踪调查（N=12000）。"
        rp.brief_findings = "透明的算法治理政策显著提升公众信任水平。"
        rp.brief_takeaway = "对数字社会与公共政策研究具有重要方法启发。"
        rp.abstract_zh = "本研究考察数字治理、社会行为与制度信任之间的因果联系。"
        summary = DigestRunSummary(
            generated_at="2026-12-04 08:00:00",
            date_from="2026-11-20",
            date_to="2026-12-04",
            days_window=14,
            journals_queried=8,
            total_fetched=1,
            skipped_seen=0,
            abstracts_enriched_crossref=0,
            rated_total=1,
            high_count=1,
            medium_count=0,
            low_count=0,
            off_topic_count=0,
            llm_mode="heuristic",
            model_name="qwen3.7-flash",
        )
        html_out = render_html_digest([rp], summary, default_theme="fresh")
        self.assertIn("ScholarMorning", html_out)
        self.assertIn("结构化文献汇报", html_out)
        self.assertIn("完整中文摘要译文", html_out)
        self.assertIn("Nature Human Behaviour", html_out)
        self.assertNotIn("trust</script>", html_out)

        md_out = render_markdown_digest([rp], summary)
        self.assertIn("Nature Human Behaviour", md_out)
        self.assertIn("完整中文摘要", md_out)

        email_html = build_email_html([rp], summary)
        self.assertIn("ScholarMorning", email_html)
        self.assertIn("研究问题", email_html)
        self.assertIn("完整中文摘要译文", email_html)
        self.assertIn("Nature Human Behaviour", email_html)
        self.assertIn("HTML 附件", email_html)


if __name__ == "__main__":
    unittest.main()
