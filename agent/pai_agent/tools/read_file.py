from __future__ import annotations

from .files import read_file as _read

MANIFEST = {
    "id": "read_file",
    "type": "tool",
    "version": "1.0",
    "capabilities": ["read_text"],
    "permissions": ["read"],
    "entry": "pai_agent.tools.read_file:run",
    "schema": {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
}


def run(root, path: str, **kwargs) -> str:
    return _read(root, path)
