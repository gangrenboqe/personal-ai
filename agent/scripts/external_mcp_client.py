"""独立的外部 MCP client —— 不 import pai_agent 的任何代码。

目的：证明 PAG 的 MCP server 能被"外部"客户端连上，而不是自己连自己。
做法：纯手工 JSON-RPC over stdio，用 subprocess 起 server，逐行发消息。

用法：
    python scripts/external_mcp_client.py [server_cwd]

输出：initialize / tools/list / tools/call 三步的真实返回。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    cwd = sys.argv[1] if len(sys.argv) > 1 else str(ROOT)
    proc = subprocess.Popen(
        [sys.executable, "-m", "pai_agent.mcp_server_pag"],
        cwd=cwd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        bufsize=1,
    )

    def send(payload: dict) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def read() -> dict:
        assert proc.stdout is not None
        line = proc.stdout.readline()
        if not line:
            err = proc.stderr.read()[:400] if proc.stderr else ""
            raise SystemExit(f"server 无响应。stderr: {err}")
        return json.loads(line)

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                         "clientInfo": {"name": "external-cli", "version": "1.0"}}})
        init = read()
        print("initialize:", json.dumps(init.get("result", {}), ensure_ascii=False))

        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = read().get("result", {}).get("tools", [])
        print("tools/list:", [t["name"] for t in tools])

        send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "word_count",
                         "arguments": {"path": "workspace/inputs/jd_aliyun.md"}}})
        called = read().get("result", {})
        print("tools/call:", json.dumps(called, ensure_ascii=False))
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
