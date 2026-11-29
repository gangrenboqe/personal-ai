"""FTS5 检索工具：search_docs(query, top_k)。"""
from __future__ import annotations

from ..memory import search_chunks


def search_docs(db_path: str, query: str, top_k: int = 5) -> list[dict]:
    return search_chunks(db_path, query, top_k=top_k)
