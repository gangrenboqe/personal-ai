from __future__ import annotations

from .files import write_file as _write

MANIFEST = {
    "id": "write_file",
    "type": "tool",
    "version": "1.0",
    "capabilities": ["write_text"],
    "permissions": ["write"],
    "entry": "pai_agent.tools.write_file:run",
    "schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    },
}


def run(root, path: str, content: str, **kwargs) -> dict:
    return _write(root, path, content)
