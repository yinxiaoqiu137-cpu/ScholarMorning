"""Configuration loader (.env, config.toml, journals.toml, research_interests.md)."""

from __future__ import annotations

import hashlib
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Journal


@dataclass(slots=True)
class FetchConfig:
    days: int = 14
    max_papers: int = 250
    enrich_missing_abstracts: bool = True
    max_crossref_enrich: int = 60
    article_types: list[str] = field(default_factory=lambda: ["article", "review"])
    proxy_url: str = ""
    timeout_seconds: int = 30


@dataclass(slots=True)
class LLMConfig:
    preset: str = "qwen"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model: str = "qwen3.7-flash"
    api_key_env: str = "DASHSCOPE_API_KEY"
    api_key: str = ""
    batch_size: int = 6
    max_workers: int = 3
    timeout_seconds: int = 90
    abstract_max_chars: int = 2400
    extra_body: dict[str, Any] = field(default_factory=dict)
    deep_brief_levels: list[str] = field(default_factory=lambda: ["high", "medium"])
    enable_search_fallback: bool = True


@dataclass(slots=True)
class DigestConfig:
    theme: str = "fresh"
    output_dir: Path = Path("outputs")
    also_write_markdown: bool = False
    write_latest_copy: bool = True
    seen_retention_days: int = 60
    cache_ttl_days: int = 14


@dataclass(slots=True)
class EmailConfig:
    enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 465
    use_ssl: bool = True
    username: str = ""
    from_addr: str = ""
    to_addrs: list[str] = field(default_factory=list)
    sender_name: str = "Q1 学术日报"
    password_env: str = "SMTP_PASSWORD"
    password: str = ""
    attach_html: bool = True
    only_send_when_new_papers: bool = True
    max_medium_in_body: int = 8
    timeout_seconds: int = 30


@dataclass(slots=True)
class AppConfig:
    project_root: Path
    fetch: FetchConfig
    llm: LLMConfig
    digest: DigestConfig
    email: EmailConfig
    journals_file: Path
    interests_file: Path
    database_file: Path
    log_file: Path
    openalex_mailto: str = ""
    journals: list[Journal] = field(default_factory=list)
    interests_text: str = ""
    interests_hash: str = ""


def load_dotenv(env_path: Path) -> dict[str, str]:
    """Parse a simple .env file into a dict and populate missing os.environ entries."""
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            loaded[key] = value
            if key not in os.environ or not os.environ[key].strip():
                os.environ[key] = value
    return loaded


def _resolve_path(root: Path, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else (root / p)


def load_journals(journals_path: Path) -> list[Journal]:
    if not journals_path.exists():
        raise FileNotFoundError(f"找不到期刊清单文件：{journals_path}")
    data = tomllib.loads(journals_path.read_text(encoding="utf-8-sig"))
    items = data.get("journals", [])
    journals: list[Journal] = []
    for item in items:
        journals.append(
            Journal(
                name=str(item.get("name", "")).strip(),
                issn_l=str(item.get("issn_l", "")).strip(),
                issns=[str(x).strip() for x in item.get("issns", []) if str(x).strip()],
                openalex_id=str(item.get("openalex_id", "")).strip(),
                publisher=str(item.get("publisher", "")).strip(),
                category=str(item.get("category", "")).strip(),
                quartile=str(item.get("quartile", "Q1")).strip(),
                note=str(item.get("note", "")).strip(),
                enabled=bool(item.get("enabled", True)),
            )
        )
    return journals


def load_app_config(project_root: Path | None = None) -> AppConfig:
    root = (project_root or Path(__file__).resolve().parent.parent).resolve()
    load_dotenv(root / ".env")

    local_cfg_path = root / "config.local.toml"
    cfg_path = local_cfg_path if local_cfg_path.exists() else (root / "config.toml")
    raw = tomllib.loads(cfg_path.read_text(encoding="utf-8-sig")) if cfg_path.exists() else {}

    fetch_raw = raw.get("fetch", {})
    fetch_cfg = FetchConfig(
        days=int(fetch_raw.get("days", 14)),
        max_papers=int(fetch_raw.get("max_papers", 250)),
        enrich_missing_abstracts=bool(fetch_raw.get("enrich_missing_abstracts", True)),
        max_crossref_enrich=int(fetch_raw.get("max_crossref_enrich", 60)),
        article_types=[str(x) for x in fetch_raw.get("article_types", ["article", "review"])],
        proxy_url=str(fetch_raw.get("proxy_url", "")).strip(),
        timeout_seconds=int(fetch_raw.get("timeout_seconds", 30)),
    )

    llm_raw = raw.get("llm", {})
    preset = str(llm_raw.get("preset", "qwen")).strip()
    preset_block = llm_raw.get(preset, {}) if isinstance(llm_raw.get(preset), dict) else {}
    preset_defaults = {
        "qwen": (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen-plus",
            "DASHSCOPE_API_KEY",
        ),
        "deepseek": (
            "https://api.deepseek.com/v1",
            "deepseek-chat",
            "DEEPSEEK_API_KEY",
        ),
    }
    default_base, default_model, default_env = preset_defaults.get(
        preset,
        ("https://api.openai.com/v1", "gpt-4o-mini", "OPENAI_API_KEY"),
    )

    api_key_env = str(preset_block.get("api_key_env", default_env)).strip()
    api_key = os.environ.get(api_key_env, "").strip()
    extra_body_raw = preset_block.get("extra_body", {})
    extra_body = dict(extra_body_raw) if isinstance(extra_body_raw, dict) else {}

    llm_cfg = LLMConfig(
        preset=preset,
        base_url=str(preset_block.get("base_url", default_base)).strip().rstrip("/"),
        model=str(preset_block.get("model", default_model)).strip(),
        api_key_env=api_key_env,
        api_key=api_key,
        batch_size=max(1, int(llm_raw.get("batch_size", 6))),
        max_workers=max(1, int(llm_raw.get("max_workers", 3))),
        timeout_seconds=int(llm_raw.get("timeout_seconds", 90)),
        abstract_max_chars=int(llm_raw.get("abstract_max_chars", 2400)),
        extra_body=extra_body,
        deep_brief_levels=[
            str(x).strip().lower()
            for x in llm_raw.get("deep_brief_levels", ["high", "medium"])
            if str(x).strip()
        ],
        enable_search_fallback=bool(llm_raw.get("enable_search_fallback", True)),
    )

    digest_raw = raw.get("digest", {})
    digest_cfg = DigestConfig(
        theme=str(digest_raw.get("theme", "fresh")).strip(),
        output_dir=_resolve_path(root, str(digest_raw.get("output_dir", "outputs"))),
        also_write_markdown=bool(digest_raw.get("also_write_markdown", False)),
        write_latest_copy=bool(digest_raw.get("write_latest_copy", True)),
        seen_retention_days=int(digest_raw.get("seen_retention_days", 60)),
        cache_ttl_days=int(digest_raw.get("cache_ttl_days", 14)),
    )

    email_raw = raw.get("email", {})
    email_pwd_env = str(email_raw.get("password_env", "SMTP_PASSWORD")).strip()
    from_addr = str(email_raw.get("from_addr", "")).strip()
    to_raw = email_raw.get("to_addrs", [])
    if isinstance(to_raw, str):
        to_addrs = [x.strip() for x in to_raw.split(",") if x.strip()]
    else:
        to_addrs = [str(x).strip() for x in to_raw if str(x).strip()]
    email_cfg = EmailConfig(
        enabled=bool(email_raw.get("enabled", False)),
        smtp_host=str(email_raw.get("smtp_host", "")).strip(),
        smtp_port=int(email_raw.get("smtp_port", 465)),
        use_ssl=bool(email_raw.get("use_ssl", True)),
        username=str(email_raw.get("username", from_addr)).strip() or from_addr,
        from_addr=from_addr,
        to_addrs=to_addrs,
        sender_name=str(email_raw.get("sender_name", "Q1 学术日报")).strip(),
        password_env=email_pwd_env,
        password=os.environ.get(email_pwd_env, "").strip(),
        attach_html=bool(email_raw.get("attach_html", True)),
        only_send_when_new_papers=bool(email_raw.get("only_send_when_new_papers", True)),
        max_medium_in_body=int(email_raw.get("max_medium_in_body", 8)),
        timeout_seconds=int(email_raw.get("timeout_seconds", 30)),
    )

    paths_raw = raw.get("paths", {})
    default_journals = _resolve_path(root, str(paths_raw.get("journals_file", "journals.toml")))
    local_journals = root / "journals.local.toml"
    journals_file = local_journals if local_journals.exists() else default_journals

    default_interests = _resolve_path(root, str(paths_raw.get("interests_file", "research_interests.md")))
    local_interests = root / "research_interests.local.md"
    interests_file = local_interests if local_interests.exists() else default_interests

    database_file = _resolve_path(root, str(paths_raw.get("database_file", "data/digest.sqlite3")))
    log_file = _resolve_path(root, str(paths_raw.get("log_file", "logs/run.log")))

    journals = load_journals(journals_file)
    interests_text = (
        interests_file.read_text(encoding="utf-8-sig").strip()
        if interests_file.exists()
        else ""
    )
    interests_hash = hashlib.sha256(interests_text.encode("utf-8")).hexdigest()[:16]

    return AppConfig(
        project_root=root,
        fetch=fetch_cfg,
        llm=llm_cfg,
        digest=digest_cfg,
        email=email_cfg,
        journals_file=journals_file,
        interests_file=interests_file,
        database_file=database_file,
        log_file=log_file,
        openalex_mailto=os.environ.get("OPENALEX_MAILTO", "").strip(),
        journals=journals,
        interests_text=interests_text,
        interests_hash=interests_hash,
    )
