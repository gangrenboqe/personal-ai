"""文件工具。所有路径都限制在 workspace/ 内；写只允许 workspace/outputs/。"""
from __future__ import annotations

import hashlib
from pathlib import Path


def _resolve(root: str | Path, rel: str, allowed: tuple[str, ...]) -> Path:
    root_path = Path(root).resolve()
    target = (root_path / rel).resolve()
    for prefix in allowed:
        base = (root_path / prefix).resolve()
        if target == base or base in target.parents:
            return target
    raise PermissionError(f"路径越界：{rel}（只允许 {', '.join(allowed)}）")


def list_dir(root: str | Path, rel: str = "workspace") -> dict:
    path = _resolve(root, rel, ("workspace",))
    if not path.exists() or not path.is_dir():
        raise FileNotFoundError(f"目录不存在：{rel}")
    items = []
    for child in sorted(path.iterdir(), key=lambda p: p.name):
        items.append({
            "name": child.name,
            "type": "dir" if child.is_dir() else "file",
            "bytes": child.stat().st_size if child.is_file() else 0,
        })
    return {"path": rel, "items": items}


def read_file(root: str | Path, rel: str) -> str:
    path = _resolve(root, rel, ("workspace/inputs", "workspace"))
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{rel}")
    return path.read_text(encoding="utf-8")


def write_file(root: str | Path, rel: str, content: str) -> dict:
    path = _resolve(root, rel, ("workspace/outputs",))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    raw = path.read_bytes()
    return {
        "path": str(path.relative_to(Path(root).resolve())),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
    }
