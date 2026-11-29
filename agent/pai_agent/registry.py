"""插件 manifest + 能力注册表。

manifest 字段：id / type / version / capabilities / permissions / entry / schema。
新增一个工具 = 在 tools/ 下加一个带 MANIFEST + run 的文件，由 tools 包自动发现；
loop.py 不感知具体工具名。
"""
from __future__ import annotations

MANIFESTS: dict[str, dict] = {}


def register(manifest: dict) -> None:
    required = ("id", "type", "version", "capabilities", "permissions", "entry", "schema")
    missing = [key for key in required if key not in manifest]
    if missing:
        raise ValueError(f"manifest 缺少字段 {missing}: {manifest.get('id')}")
    MANIFESTS[manifest["id"]] = manifest


def all_manifests(kind: str | None = None) -> list[dict]:
    items = list(MANIFESTS.values())
    if kind:
        items = [m for m in items if m["type"] == kind]
    return sorted(items, key=lambda m: (m["type"], m["id"]))


def get(manifest_id: str) -> dict | None:
    return MANIFESTS.get(manifest_id)
