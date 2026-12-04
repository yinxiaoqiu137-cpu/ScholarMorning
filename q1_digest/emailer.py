"""Zero-dependency SMTP email delivery for Q1 Paper Digest."""

from __future__ import annotations

import html
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

from .config import EmailConfig
from .models import DigestRunSummary, RatedPaper


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _render_email_card(rp: RatedPaper, *, accent: str, include_full_abstract: bool = True) -> str:
    p = rp.paper
    title_zh = _esc(rp.title_zh or p.title)
    title_en = _esc(p.title)
    show_en = (rp.title_zh or "").strip().lower() != p.title.strip().lower()
    tags = " · ".join(
        [t for t in [rp.method_tag, *rp.subtopics] if t]
    )
    tags_html = (
        f'<div style="font-size:12px;color:{accent};margin-bottom:6px;font-weight:600;">{_esc(tags)} · 相关度 {rp.score}</div>'
        if tags
        else f'<div style="font-size:12px;color:{accent};margin-bottom:6px;font-weight:600;">相关度 {rp.score}</div>'
    )
    en_html = (
        f'<div style="font-size:13px;color:#64748b;margin-top:2px;">{title_en}</div>'
        if show_en
        else ""
    )

    if rp.has_structured_brief:
        rows = []
        if rp.brief_problem:
            rows.append(f'<div style="margin:4px 0;"><strong>📌 研究问题：</strong>{_esc(rp.brief_problem)}</div>')
        if rp.brief_method:
            rows.append(f'<div style="margin:4px 0;"><strong>🧪 样本与方法：</strong>{_esc(rp.brief_method)}</div>')
        if rp.brief_findings:
            rows.append(f'<div style="margin:4px 0;"><strong>💡 核心发现：</strong>{_esc(rp.brief_findings)}</div>')
        if rp.brief_takeaway:
            rows.append(f'<div style="margin:4px 0;"><strong>🎯 启发关联：</strong>{_esc(rp.brief_takeaway)}</div>')
        body_html = (
            f'<div style="background:#f8fafc;border-left:3px solid {accent};padding:10px 12px;margin:10px 0;font-size:13px;color:#1e293b;line-height:1.6;">'
            f'{"".join(rows)}</div>'
        )
    else:
        reason_html = (
            f'<div style="background:#f8fafc;border-left:3px solid {accent};padding:8px 10px;margin:8px 0;font-size:13px;color:#334155;"><strong>推荐理由：</strong>{_esc(rp.reason_zh)}</div>'
            if rp.reason_zh
            else ""
        )
        summary_html = (
            f'<p style="margin:6px 0 0;font-size:14px;color:#1e293b;line-height:1.6;">{_esc(rp.summary_zh)}</p>'
            if rp.summary_zh
            else ""
        )
        body_html = reason_html + summary_html

    abs_zh_html = (
        f'<div style="background:#f1f5f9;border-radius:8px;padding:10px 12px;margin-top:8px;font-size:13px;color:#334155;line-height:1.68;">'
        f'<div style="font-size:12px;font-weight:700;color:#475569;margin-bottom:4px;">📖 完整中文摘要译文</div>'
        f'{_esc(rp.abstract_zh)}</div>'
        if (include_full_abstract and rp.abstract_zh)
        else ""
    )

    return f"""
    <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:14px 16px;margin-bottom:14px;">
      {tags_html}
      <div style="font-size:16px;font-weight:700;line-height:1.4;">
        <a href="{_esc(p.best_url)}" style="color:#0f172a;text-decoration:none;">{title_zh}</a>
      </div>
      {en_html}
      <div style="font-size:12px;color:#64748b;margin-top:6px;">
        <strong>{_esc(p.journal)}</strong> · {_esc(p.publication_date or '')}
      </div>
      {body_html}
      {abs_zh_html}
    </div>
    """


def build_email_html(
    rated_papers: list[RatedPaper],
    summary: DigestRunSummary,
    *,
    max_medium: int = 8,
) -> str:
    """Build a clean, email-client-friendly HTML body with inline styles."""
    high_items = [r for r in rated_papers if r.relevance == "high"]
    med_items = [r for r in rated_papers if r.relevance == "medium"][:max_medium]

    high_html = (
        "".join(_render_email_card(r, accent="#059669", include_full_abstract=True) for r in high_items)
        if high_items
        else '<p style="color:#64748b;font-size:14px;">本期暂无高相关新论文。</p>'
    )

    med_block = ""
    if med_items:
        med_cards = "".join(_render_email_card(r, accent="#2563eb", include_full_abstract=False) for r in med_items)
        extra_note = (
            f"（仅展示前 {len(med_items)} 篇，其余见附件完整交互版日报）"
            if summary.medium_count > len(med_items)
            else ""
        )
        med_block = f"""
        <h2 style="font-size:17px;color:#1e293b;margin:22px 0 10px;">✨ 中相关参考（共 {summary.medium_count} 篇）{extra_note}</h2>
        {med_cards}
        """

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"></head>
<body style="margin:0;padding:16px;background:#f1f5f9;font-family:'PingFang SC','Microsoft YaHei',Arial,sans-serif;">
  <div style="max-width:740px;margin:0 auto;">
    <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:18px 20px;margin-bottom:16px;">
      <h1 style="margin:0 0 6px;font-size:20px;color:#0f172a;">ScholarMorning 学者早报 · {_esc(summary.date_to)}</h1>
      <p style="margin:0;font-size:13px;color:#64748b;">
        覆盖 {_esc(summary.date_from)} 至 {_esc(summary.date_to)} · {summary.journals_queried} 本 SSCI Q1 期刊 · 模型：{_esc(summary.model_name)}
      </p>
      <div style="margin-top:12px;font-size:13px;color:#0f172a;">
        <span style="display:inline-block;background:#ecfdf5;color:#047857;padding:4px 10px;border-radius:999px;margin-right:6px;font-weight:600;">🎯 高相关 {summary.high_count}</span>
        <span style="display:inline-block;background:#eff6ff;color:#1d4ed8;padding:4px 10px;border-radius:999px;margin-right:6px;font-weight:600;">✨ 中相关 {summary.medium_count}</span>
        <span style="display:inline-block;background:#f3f4f6;color:#475569;padding:4px 10px;border-radius:999px;margin-right:6px;">📂 低相关 {summary.low_count}</span>
        <span style="display:inline-block;background:#f8fafc;color:#64748b;padding:4px 10px;border-radius:999px;">本次新文 {summary.rated_total}</span>
      </div>
    </div>

    <h2 style="font-size:17px;color:#1e293b;margin:16px 0 10px;">🎯 高相关推荐（共 {summary.high_count} 篇）</h2>
    {high_html}

    {med_block}

    <div style="margin-top:20px;padding:12px 14px;background:#ffffff;border:1px dashed #cbd5e1;border-radius:10px;font-size:12px;color:#64748b;line-height:1.6;">
      💡 完整交互版离线日报（支持关键词搜索、5 套阅读版式切换、标已读/收藏、导出 BibTeX &amp; Markdown、查看全部低相关/领域外论文与英文原摘要）已作为 <strong>HTML 附件</strong> 随信发送，下载后用浏览器打开即可。
    </div>
  </div>
</body>
</html>"""


def send_digest_email(
    email_cfg: EmailConfig,
    rated_papers: list[RatedPaper],
    summary: DigestRunSummary,
    *,
    html_attachment: Path | None = None,
) -> None:
    """Send the digest email via SMTP (SSL or STARTTLS)."""
    if not email_cfg.smtp_host or not email_cfg.from_addr or not email_cfg.to_addrs:
        raise ValueError("邮件配置不完整，请检查 config.toml 中的 [email] 配置。")
    if not email_cfg.password:
        raise ValueError(
            f"未配置邮箱授权码/专用密码（环境变量 {email_cfg.password_env} 为空）。"
        )

    subject = (
        f"[ScholarMorning 学者早报 {summary.date_to}] 高相关 {summary.high_count} 篇 · "
        f"中相关 {summary.medium_count} 篇（共 {summary.rated_total} 篇新文）"
    )
    html_body = build_email_html(
        rated_papers, summary, max_medium=email_cfg.max_medium_in_body
    )

    plain_lines = [
        f"Q1 学术日报 ({summary.date_from} ~ {summary.date_to})",
        f"高相关 {summary.high_count} 篇 | 中相关 {summary.medium_count} 篇 | 低相关 {summary.low_count} 篇 | 共 {summary.rated_total} 篇新文",
        "",
    ]
    for idx, r in enumerate([x for x in rated_papers if x.relevance == "high"], start=1):
        plain_lines.append(f"{idx}. {r.title_zh} ({r.paper.journal}, {r.paper.publication_date})")
        plain_lines.append(f"   {r.paper.best_url}")
        if r.reason_zh:
            plain_lines.append(f"   理由：{r.reason_zh}")
        plain_lines.append("")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((email_cfg.sender_name, email_cfg.from_addr))
    msg["To"] = ", ".join(email_cfg.to_addrs)
    msg.set_content("\n".join(plain_lines), subtype="plain", charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")

    if email_cfg.attach_html and html_attachment and html_attachment.exists():
        msg.add_attachment(
            html_attachment.read_bytes(),
            maintype="text",
            subtype="html",
            filename=html_attachment.name,
        )

    _smtp_deliver(email_cfg, msg)


def send_test_email(email_cfg: EmailConfig) -> None:
    """Send a quick connectivity test email."""
    if not email_cfg.password:
        raise ValueError(
            f"未配置邮箱授权码/专用密码，请先在 .env 中填写 {email_cfg.password_env}=你的专用密码"
        )
    msg = EmailMessage()
    msg["Subject"] = "[Q1学术日报] 邮箱发信配置测试成功"
    msg["From"] = formataddr((email_cfg.sender_name, email_cfg.from_addr))
    msg["To"] = ", ".join(email_cfg.to_addrs)
    msg.set_content(
        "恭喜！你的 Q1 学术日报 SMTP 邮件推送已配置成功。\n"
        "每天早上 8:00 后台任务运行完成后，系统会自动将当天的 SSCI Q1 论文中文日报发送到本邮箱。",
        subtype="plain",
        charset="utf-8",
    )
    _smtp_deliver(email_cfg, msg)


def _smtp_deliver(email_cfg: EmailConfig, msg: EmailMessage) -> None:
    ctx = ssl.create_default_context()
    if email_cfg.use_ssl:
        with smtplib.SMTP_SSL(
            email_cfg.smtp_host,
            email_cfg.smtp_port,
            timeout=email_cfg.timeout_seconds,
            context=ctx,
        ) as server:
            server.login(email_cfg.username or email_cfg.from_addr, email_cfg.password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(
            email_cfg.smtp_host,
            email_cfg.smtp_port,
            timeout=email_cfg.timeout_seconds,
        ) as server:
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
            server.login(email_cfg.username or email_cfg.from_addr, email_cfg.password)
            server.send_message(msg)
