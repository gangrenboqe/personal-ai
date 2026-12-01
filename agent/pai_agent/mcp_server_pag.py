"""PAG 的 MCP server：把两个动作工具暴露给外部客户端。

JSON-RPC 2.0 over stdio；每条消息一行 JSON；🔴 stdout 只输出 JSON，调试一律走 stderr。
跑法：python -m pai_agent.mcp_server_pag
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pai_agent.tools import MANIFESTS, dispatch  # noqa: E402

# 只暴露两个动作工具；模型/记忆后端插件不暴露（它们不是"工具"）。
EXPOSED = ("read_file", "word_count")


def _tools() -> list[dict]:
    return [
        {
            "name": manifest["id"],
            "description": f"PAG 工具 {manifest['id']}（{manifest['type']}）",
            "inputSchema": manifest["schema"],
        }
        for manifest in MANIFESTS.values()
        if manifest["id"] in EXPOSED
    ]


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(req_id, result: dict) -> None:
    _emit({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id, code: int, message: str) -> None:
    _emit({"jsonrpc": "2.0", "id": req_id,
           "error": {"code": code, "message": message}})


def main() -> int:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = req.get("method")
        req_id = req.get("id")
        if method == "initialize":
            _result(req_id, {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pag", "version": "2.0"},
            })
        elif method == "tools/list":
            _result(req_id, {"tools": _tools()})
        elif method == "tools/call":
            params = req.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}
            if name not in EXPOSED:
                _error(req_id, -32602, f"工具未暴露：{name}")
                continue
            try:
                out = dispatch(name, args, ROOT)
                _result(req_id, {"content": [{"type": "text",
                                              "text": json.dumps(out, ensure_ascii=False)}]})
            except Exception as exc:  # noqa: BLE001
                _result(req_id, {"content": [{"type": "text", "text": f"错误：{exc}"}],
                                 "isError": True})
        elif method == "notifications/initialized":
            continue
        else:
            _error(req_id, -32601, f"未知方法：{method}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
