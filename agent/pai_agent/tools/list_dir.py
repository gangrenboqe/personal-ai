from __future__ import annotations

from .files import list_dir as _list

MANIFEST = {
    "id": "list_dir",
    "type": "tool",
    "version": "1.0",
    "capabilities": ["list_directory"],
    "permissions": ["read"],
    "entry": "pai_agent.tools.list_dir:run",
    "schema": {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": [],
    },
}


def run(root, path: str = "workspace", **kwargs) -> dict:
    return _list(root, path)
