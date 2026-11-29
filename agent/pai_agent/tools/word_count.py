"""P1 新增工具示例：验证「加一个文件即可被发现，核心 loop.py 零改动」。"""
from __future__ import annotations

import re

MANIFEST = {
    "id": "word_count",
    "type": "tool",
    "version": "1.0",
    "capabilities": ["text_stats"],
    "permissions": [],
    "entry": "pai_agent.tools.word_count:run",
    "schema": {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    },
}


def run(root, text: str | None = None, path: str | None = None, **kwargs) -> dict:
    if text is None and path:
        from .files import read_file

        text = read_file(root, path)
    text = text or ""
    return {
        "chars": len(text),
        "lines": len(text.splitlines()),
        "words": len(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", text)),
    }
