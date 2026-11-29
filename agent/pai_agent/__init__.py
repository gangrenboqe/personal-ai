"""PAI Agent · P0：个人任务执行器原型。

范围：任务拆解 + 工具调用 + 执行日志 + 交付前自检。
⛔ P0 不做多工具编排、MCP、审批流、浏览器、shell。
"""
from __future__ import annotations

import sys
from pathlib import Path

# 允许在项目目录内 import 仓库根下的 personal_ai（P0 默认离线，不调用模型）
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

__version__ = "0.1.0-p0"
