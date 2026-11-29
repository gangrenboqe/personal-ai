"""P1 工具插件：自动发现带 MANIFEST + run 的模块。

新增工具：加 tools/xxx.py（含 MANIFEST 与 run），核心 loop.py 无需改动。
"""
from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

from .. import registry
from . import files, search  # 共享实现，不是工具本身

TOOLS: dict[str, callable] = {}
MANIFESTS: dict[str, dict] = {}


def _discover() -> None:
    for info in pkgutil.iter_modules(__path__):
        if info.name in ("files", "search", "__init__"):
            continue
        module = importlib.import_module(f"{__name__}.{info.name}")
        manifest = getattr(module, "MANIFEST", None)
        runner = getattr(module, "run", None)
        if manifest and runner:
            TOOLS[manifest["id"]] = runner
            MANIFESTS[manifest["id"]] = manifest
            registry.register(manifest)


_discover()


def ids() -> list[str]:
    return sorted(TOOLS)


def dispatch(tool: str, args: dict, root: str | Path, db_path: str | None = None):
    if tool not in TOOLS:
        raise ValueError(f"工具不在白名单：{tool}")
    return TOOLS[tool](root, db_path=db_path, **args)


__all__ = ["TOOLS", "MANIFESTS", "ids", "dispatch", "files", "search"]
