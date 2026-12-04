"""Zero-dependency HTTP helper built on Python standard library urllib."""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class HttpError(RuntimeError):
    """Raised when an HTTP request fails after retries."""

    def __init__(self, message: str, status_code: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class HttpClient:
    """Simple JSON HTTP client with proxy support and exponential backoff retries."""

    def __init__(
        self,
        *,
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff_base: float = 1.2,
        proxy_url: str = "",
        user_agent: str = "Q1PaperDigest/1.0 (https://github.com/local/q1-paper-digest)",
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.proxy_url = proxy_url.strip()
        self.user_agent = user_agent
        self._opener = self._build_opener()

    def _build_opener(self) -> urllib.request.OpenerDirector:
        handlers: list[urllib.request.BaseHandler] = []
        if self.proxy_url:
            handlers.append(
                urllib.request.ProxyHandler(
                    {"http": self.proxy_url, "https": self.proxy_url}
                )
            )
        ctx = ssl.create_default_context()
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
        return urllib.request.build_opener(*handlers)

    def request_json(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        req_headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }
        if headers:
            req_headers.update(headers)

        data: bytes | None = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json; charset=utf-8")

        effective_timeout = timeout if timeout is not None else self.timeout
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(
                url,
                data=data,
                headers=req_headers,
                method=method.upper(),
            )
            try:
                with self._opener.open(req, timeout=effective_timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    if not raw.strip():
                        return {}
                    return json.loads(raw)
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="replace")
                except Exception:
                    pass
                retryable = exc.code in {408, 429, 500, 502, 503, 504}
                last_exc = HttpError(
                    f"HTTP {exc.code} for {url}: {body[:300]}",
                    status_code=exc.code,
                    body=body,
                )
                if retryable and attempt < self.max_retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    sleep_s = self.backoff_base * (2**attempt)
                    if retry_after and retry_after.isdigit():
                        sleep_s = max(sleep_s, min(float(retry_after), 20.0))
                    time.sleep(sleep_s)
                    continue
                raise last_exc from exc
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                last_exc = HttpError(f"Request failed for {url}: {exc}")
                if attempt < self.max_retries:
                    time.sleep(self.backoff_base * (2**attempt))
                    continue
                raise last_exc from exc

        assert last_exc is not None
        raise last_exc

    def get_json(
        self,
        base_url: str,
        params: dict[str, Any] | None = None,
        *,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        url = base_url
        if params:
            filtered = {k: v for k, v in params.items() if v is not None and v != ""}
            if filtered:
                qs = urllib.parse.urlencode(filtered, safe=":,|")
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}{qs}"
        return self.request_json(url, method="GET", headers=headers, timeout=timeout)

    def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        return self.request_json(
            url,
            method="POST",
            headers=headers,
            payload=payload,
            timeout=timeout,
        )
