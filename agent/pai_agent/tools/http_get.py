"""http_get：只允许白名单域名；默认白名单为空（除 localhost/example.com）。"""
from __future__ import annotations

import os
import urllib.request
from urllib.parse import urlparse

MANIFEST = {
    "id": "http_get",
    "type": "tool",
    "version": "1.0",
    "capabilities": ["http_get"],
    "permissions": ["network"],
    "entry": "pai_agent.tools.http_get:run",
    "schema": {
        "type": "object",
        "properties": {"url": {"type": "string"}},
        "required": ["url"],
    },
}

_DEFAULT_ALLOW = ("example.com", "127.0.0.1", "localhost")


def _allowlist() -> set[str]:
    raw = os.environ.get("PAI_HTTP_ALLOWLIST", "").strip()
    if not raw:
        return set(_DEFAULT_ALLOW)
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def run(root, url: str, timeout: int = 10, **kwargs) -> dict:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise PermissionError(f"只允许 http/https 且带域名：{url}")
    host = parsed.hostname.lower()
    if host not in _allowlist():
        raise PermissionError(f"域名不在白名单：{host}（PAI_HTTP_ALLOWLIST）")
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        body = resp.read(4000).decode("utf-8", errors="replace")
        return {"url": url, "status": resp.status, "body": body}
