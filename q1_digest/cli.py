"""Command-line interface for Q1 Paper Digest."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from .config import AppConfig, load_app_config
from .emailer import send_digest_email, send_test_email
from .html_renderer import THEMES, render_html_digest, render_markdown_digest
from .http_client import HttpClient
from .llm import rate_papers
from .models import DigestRunSummary
from .openalex import enrich_missing_abstracts_crossref, fetch_recent_papers
from .storage import DigestStore


def _append_log(log_file: Path, line: str) -> None:
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {line}\n")
    except Exception:
        pass


def _print_step(msg: str) -> None:
    print(f"[Q1 Digest] {msg}", flush=True)


def _unique_output_path(output_dir: Path, stem: str, suffix: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate = output_dir / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate
    idx = 2
    while True:
        candidate = output_dir / f"{stem}-{idx}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def _cmd_init(cfg: AppConfig) -> int:
    env_path = cfg.project_root / ".env"
    print("=== ScholarMorning 交互初始化向导 ===")
    print("本工具无需 Gmail，直接从 OpenAlex 免费拉取目标 Q1 期刊新论文。")
    print("若需 AI 自动评级与简体中文翻译，请输入你的 API Key（留空可先用离线预览模式）：\n")

    choice = input("选择模型服务 [1=通义千问/阿里云百炼(默认) / 2=DeepSeek / 3=其他OpenAI兼容接口] (默认 1): ").strip()
    if choice == "2":
        key_name = "DEEPSEEK_API_KEY"
        key_val = input("请输入 DEEPSEEK_API_KEY (可留空稍后在 .env 填写): ").strip()
    elif choice == "3":
        key_name = "OPENAI_API_KEY"
        key_val = input("请输入 OPENAI_API_KEY (可留空稍后在 .env 填写): ").strip()
    else:
        key_name = "DASHSCOPE_API_KEY"
        key_val = input("请输入通义千问 DASHSCOPE_API_KEY (可留空稍后在 .env 填写): ").strip()

    mailto = input("可选：输入邮箱用于 OpenAlex 官方礼貌池加速（直接回车跳过）: ").strip()

    lines = [
        "# 由 q1_digest init 生成，请勿提交到公开仓库",
        f"DASHSCOPE_API_KEY={key_val if key_name == 'DASHSCOPE_API_KEY' else ''}",
        f"DEEPSEEK_API_KEY={key_val if key_name == 'DEEPSEEK_API_KEY' else ''}",
        f"OPENAI_API_KEY={key_val if key_name == 'OPENAI_API_KEY' else ''}",
        f"OPENALEX_MAILTO={mailto}",
        "",
    ]
    env_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n已写入凭据文件：{env_path}")
    if choice == "2":
        print("提示：请打开 config.toml，把 [llm] 下的 preset 改为 \"deepseek\"。")
    elif choice == "3":
        print("提示：请打开 config.toml，把 [llm] 下的 preset 改为 \"openai_compatible\" 并填好 base_url 和 model。")
    print("接下来你可以运行：python run.py doctor")
    return 0


def _cmd_doctor(cfg: AppConfig) -> int:
    enabled = [j for j in cfg.journals if j.enabled]
    print("=== Q1 Paper Digest 环境自检 ===")
    print(f"项目目录      : {cfg.project_root}")
    print(f"Python 版本   : {sys.version.split()[0]}")
    print(f"启用 Q1 期刊  : {len(enabled)} / {len(cfg.journals)} 本 ({cfg.journals_file.name})")
    print(f"研究兴趣文件  : {'已就绪' if cfg.interests_text else '缺失或为空'} ({cfg.interests_file.name})")
    print(f"AI 模型预设   : {cfg.llm.preset} ({cfg.llm.model} @ {cfg.llm.base_url})")
    print(
        f"API Key 状态  : {'已配置 ' + cfg.llm.api_key_env if cfg.llm.api_key else '未配置（将使用离线关键词预览模式）'}"
    )
    print(f"默认抓取窗口  : 最近 {cfg.fetch.days} 天（上限 {cfg.fetch.max_papers} 篇）")
    print(f"默认阅读版式  : {cfg.digest.theme}")
    print(f"代理配置      : {cfg.fetch.proxy_url or '跟随系统代理'}")
    email_status = (
        f"已开启 ({cfg.email.from_addr} -> {', '.join(cfg.email.to_addrs)} @ {cfg.email.smtp_host}:{cfg.email.smtp_port}, "
        + ("已配密码" if cfg.email.password else f"待在 .env 填 {cfg.email.password_env}")
        + ")"
        if cfg.email.enabled
        else "未开启"
    )
    print(f"邮件自动推送  : {email_status}")
    print(f"输出目录      : {cfg.digest.output_dir}")
    return 0


def _cmd_journals(cfg: AppConfig) -> int:
    print(f"共配置 {len(cfg.journals)} 本期刊（文件：{cfg.journals_file}）：\n")
    for idx, j in enumerate(cfg.journals, start=1):
        flag = "ON " if j.enabled else "OFF"
        print(f"{idx:2d}. [{flag}] {j.name} | ISSN: {j.issn_l} | ID: {j.openalex_id} | {j.category}")
    return 0


def _cmd_reset_seen(cfg: AppConfig) -> int:
    store = DigestStore(cfg.database_file)
    count = store.clear_seen()
    print(f"已清空历史已读去重记录（共移除 {count} 条），下次运行将重新拉取时间窗口内的全部论文。")
    return 0


def _cmd_test_email(cfg: AppConfig) -> int:
    print(
        f"正在测试发信：{cfg.email.from_addr} -> {', '.join(cfg.email.to_addrs)} "
        f"({cfg.email.smtp_host}:{cfg.email.smtp_port})..."
    )
    try:
        send_test_email(cfg.email)
        print("测试邮件发送成功！请查收收件箱。")
        _append_log(cfg.log_file, f"TEST EMAIL OK -> {', '.join(cfg.email.to_addrs)}")
        return 0
    except Exception as exc:
        print(f"测试邮件发送失败：{exc}", file=sys.stderr)
        _append_log(cfg.log_file, f"TEST EMAIL FAILED: {exc}")
        return 1


def _cmd_run(cfg: AppConfig, args: argparse.Namespace) -> int:
    today_str = datetime.now().strftime("%Y-%m-%d")
    auto_stamp_file = cfg.database_file.parent / "last_auto_run.txt"

    if args.auto_daily:
        # Before 08:00, wait for the 08:00 trigger rather than running at e.g. 01:00 AM after midnight logon
        if datetime.now().hour < 8:
            return 0
        if auto_stamp_file.exists():
            try:
                if auto_stamp_file.read_text(encoding="utf-8-sig").strip() == today_str:
                    return 0
            except OSError:
                pass

    days = args.days if args.days is not None else cfg.fetch.days
    max_papers = args.max_papers if args.max_papers is not None else cfg.fetch.max_papers
    theme = args.theme or cfg.digest.theme
    use_llm = not args.no_llm
    dry_run = bool(args.dry_run)

    enabled_journals = [j for j in cfg.journals if j.enabled]
    if args.journal:
        needle = args.journal.lower().strip()
        enabled_journals = [j for j in enabled_journals if needle in j.name.lower()]
        if not enabled_journals:
            print(f"未找到名称包含 '{args.journal}' 的启用期刊。", file=sys.stderr)
            return 1

    store = DigestStore(cfg.database_file)
    store.prune(
        seen_retention_days=cfg.digest.seen_retention_days,
        cache_ttl_days=cfg.digest.cache_ttl_days,
    )

    ua = (
        f"Q1PaperDigest/0.1 (mailto:{cfg.openalex_mailto})"
        if cfg.openalex_mailto
        else "Q1PaperDigest/0.1 (https://local/q1-paper-digest)"
    )
    http = HttpClient(
        timeout=float(cfg.fetch.timeout_seconds),
        proxy_url=cfg.fetch.proxy_url,
        user_agent=ua,
    )

    _print_step(f"开始从 OpenAlex 拉取 {len(enabled_journals)} 本 Q1 期刊最近 {days} 天的新论文...")
    fetched, start_date, end_date = fetch_recent_papers(
        enabled_journals,
        http,
        days=days,
        max_papers=max_papers,
        article_types=cfg.fetch.article_types,
        mailto=cfg.openalex_mailto,
        on_progress=_print_step,
    )
    _print_step(f"OpenAlex 共返回 {len(fetched)} 篇论文。")

    if args.ignore_seen:
        papers_to_process = fetched
        skipped_seen = 0
    else:
        papers_to_process, skipped_seen = store.filter_unseen(fetched)
        if skipped_seen:
            _print_step(f"历史去重跳过 {skipped_seen} 篇，本次待处理 {len(papers_to_process)} 篇。")

    enriched_crossref = 0
    if cfg.fetch.enrich_missing_abstracts and papers_to_process:
        missing_count = sum(1 for p in papers_to_process if not p.abstract and p.canonical_doi)
        if missing_count:
            _print_step(
                f"发现 {missing_count} 篇论文缺少摘要，正在尝试通过免费的 Crossref 补全..."
            )
            enriched_crossref = enrich_missing_abstracts_crossref(
                papers_to_process,
                http,
                max_requests=cfg.fetch.max_crossref_enrich,
                mailto=cfg.openalex_mailto,
            )
            _print_step(f"Crossref 成功补全 {enriched_crossref} 篇摘要。")

    _print_step("开始按研究兴趣评级与中文总结...")
    rated, warnings = rate_papers(
        papers_to_process,
        interests_text=cfg.interests_text,
        interests_hash=cfg.interests_hash,
        llm_cfg=cfg.llm,
        http=http,
        store=store,
        use_llm=use_llm,
        on_progress=_print_step,
    )

    actual_llm_mode = "llm" if (use_llm and cfg.llm.api_key) else "heuristic"
    high_count = sum(1 for r in rated if r.relevance == "high")
    medium_count = sum(1 for r in rated if r.relevance == "medium")
    low_count = sum(1 for r in rated if r.relevance == "low")
    off_count = sum(1 for r in rated if r.relevance == "off_topic")

    summary = DigestRunSummary(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        date_from=start_date.isoformat(),
        date_to=end_date.isoformat(),
        days_window=days,
        journals_queried=len(enabled_journals),
        total_fetched=len(fetched),
        skipped_seen=skipped_seen,
        abstracts_enriched_crossref=enriched_crossref,
        rated_total=len(rated),
        high_count=high_count,
        medium_count=medium_count,
        low_count=low_count,
        off_topic_count=off_count,
        llm_mode=actual_llm_mode,
        model_name=cfg.llm.model,
        warnings=warnings,
    )

    stem = f"q1-digest-{end_date.isoformat()}"
    if dry_run:
        stem += "-preview"
    html_path = _unique_output_path(cfg.digest.output_dir, stem, ".html")
    html_content = render_html_digest(rated, summary, default_theme=theme)
    html_path.write_text(html_content, encoding="utf-8")

    latest_path: Path | None = None
    if cfg.digest.write_latest_copy and not dry_run and rated:
        latest_path = cfg.digest.output_dir / "latest.html"
        latest_path.write_text(html_content, encoding="utf-8")

    md_path: Path | None = None
    if cfg.digest.also_write_markdown or args.markdown:
        md_path = _unique_output_path(cfg.digest.output_dir, stem, ".md")
        md_path.write_text(render_markdown_digest(rated, summary), encoding="utf-8")

    if warnings:
        for w in warnings:
            print(f"[警告] {w}", file=sys.stderr, flush=True)

    llm_succeeded = (not use_llm) or (not cfg.llm.api_key) or any(
        r.rating_source in {"llm", "cache"} for r in rated
    )
    if not dry_run and papers_to_process and llm_succeeded:
        store.mark_seen(papers_to_process)
    elif not dry_run and papers_to_process and not llm_succeeded:
        print(
            "[提示] 本次 AI 评级全部失败，已跳过写入已看去重记录，修正 API 配置后重跑即可。",
            file=sys.stderr,
            flush=True,
        )

    email_note = "未启用"
    should_send_email = cfg.email.enabled and (not dry_run) and (not args.no_email)
    if should_send_email:
        if cfg.email.only_send_when_new_papers and not rated:
            email_note = "本次无新增论文，已跳过发信"
        elif not cfg.email.password:
            email_note = f"跳过（请在 .env 中填写 {cfg.email.password_env} 以开启自动发信）"
        else:
            try:
                _print_step(f"正在发送日报邮件至 {', '.join(cfg.email.to_addrs)}...")
                send_digest_email(
                    cfg.email,
                    rated,
                    summary,
                    html_attachment=html_path,
                )
                email_note = f"已发送至 {', '.join(cfg.email.to_addrs)}"
            except Exception as exc:
                email_note = f"发送失败（不影响本地 HTML 日报）：{exc}"
                print(f"[警告] 邮件{email_note}", file=sys.stderr, flush=True)

    if args.auto_daily and llm_succeeded:
        try:
            auto_stamp_file.parent.mkdir(parents=True, exist_ok=True)
            auto_stamp_file.write_text(today_str, encoding="utf-8")
        except OSError:
            pass

    _append_log(
        cfg.log_file,
        f"RUN OK days={days} fetched={len(fetched)} new={len(rated)} "
        f"high={high_count} med={medium_count} html={html_path.name} email={email_note}",
    )

    print("\n================ 运行汇总 ================")
    print(f"覆盖时间   : {summary.date_from} ~ {summary.date_to}（近 {days} 天）")
    print(f"本次新论文 : {summary.rated_total} 篇（跳过已看 {skipped_seen} 篇）")
    print(f"相关度分布 : 高相关 {high_count} | 中相关 {medium_count} | 低相关 {low_count} | 领域外 {off_count}")
    print(f"HTML 日报  : {html_path}")
    if latest_path:
        print(f"固定入口   : {latest_path}")
    if md_path:
        print(f"Markdown   : {md_path}")
    print(f"邮件推送   : {email_note}")
    if dry_run:
        print("模式提示   : 当前为 --dry-run 预览模式，未写入已读去重记录。")
    print("==========================================\n")

    if args.open:
        webbrowser.open(html_path.resolve().as_uri())

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scholar-morning",
        description="免邮箱自动拉取目标 SSCI/SCI Q1 期刊论文，按研究兴趣 AI 分级翻译并生成离线 HTML 早报",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init", help="交互式配置 AI API Key（写入 .env）")
    sub.add_parser("doctor", help="离线检查环境、期刊清单与配置状态")
    sub.add_parser("journals", help="查看当前追踪的全部 Q1 期刊及 ISSN")
    sub.add_parser("reset-seen", help="清空历史去重记录，以便重新拉取近期论文")
    sub.add_parser("test-email", help="发送一封测试邮件以验证 SMTP 邮箱发信配置")

    # Root-level run flags (also supported without specifying subcommand)
    parser.add_argument("--days", type=int, default=None, help="拉取最近多少天的论文，例如 7 或 30")
    parser.add_argument("--max-papers", type=int, default=None, help="本次最多拉取多少篇论文")
    parser.add_argument(
        "--theme",
        choices=[t[0] for t in THEMES],
        default=None,
        help="默认 HTML 阅读版式",
    )
    parser.add_argument("--journal", type=str, default=None, help="仅抓取名称包含该关键词的期刊")
    parser.add_argument("--no-llm", action="store_true", help="跳过大模型，使用本地关键词预览模式（零费用）")
    parser.add_argument("--no-email", action="store_true", help="本次运行跳过邮件发送")
    parser.add_argument("--dry-run", action="store_true", help="预览模式：生成日报但不写入历史去重记录")
    parser.add_argument("--ignore-seen", action="store_true", help="忽略历史去重，强制包含近期已看论文")
    parser.add_argument("--markdown", action="store_true", help="同时导出 Markdown 副本")
    parser.add_argument("--open", action="store_true", help="生成后自动用默认浏览器打开 HTML 日报")
    parser.add_argument(
        "--auto-daily",
        action="store_true",
        help="定时任务防漏跑模式：每天 08:00 后仅成功执行一次，当天后续兜底触发自动跳过",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_app_config()

    if args.command == "init":
        return _cmd_init(cfg)
    if args.command == "doctor":
        return _cmd_doctor(cfg)
    if args.command == "journals":
        return _cmd_journals(cfg)
    if args.command == "reset-seen":
        return _cmd_reset_seen(cfg)
    if args.command == "test-email":
        return _cmd_test_email(cfg)
    return _cmd_run(cfg, args)
