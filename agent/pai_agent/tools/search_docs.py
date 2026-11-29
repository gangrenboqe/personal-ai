from __future__ import annotations

from pathlib import Path

from .search import search_docs as _search

MANIFEST = {
    "id": "search_docs",
    "type": "tool",
    "version": "1.0",
    "capabilities": ["fts5_search"],
    "permissions": ["read"],
    "entry": "pai_agent.tools.search_docs:run",
    "schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "top_k": {"type": "integer"},
        },
        "required": ["query"],
    },
}


def run(root, query: str, top_k: int = 5, db_path: str | None = None, **kwargs) -> list[dict]:
    path = db_path or str(Path(root) / "data" / "pai_agent.db")
    return _search(path, query, top_k=int(top_k))
