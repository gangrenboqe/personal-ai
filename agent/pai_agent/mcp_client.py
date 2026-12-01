"""MCP client：连外部 MCP server（JSON-RPC over stdio），列出工具、调用工具。

只实现四个方法：initialize / tools/list / tools/call / notifications/initialized。
每条消息一行 JSON；对端 stdout 必须只有 JSON，杂音一律视为错误。
"""
from __future__ import annotations

import json
import subprocess


class MCPError(RuntimeError):
    pass


class MCPClient:
    """一个最小的 MCP stdio 客户端。"""

    def __init__(self, command: list[str], cwd: str | None = None,
                 timeout: float = 30.0) -> None:
        self.command = command
        self.timeout = timeout
        self.proc = subprocess.Popen(
            command,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._id = 0
        self.server_info: dict = {}
        self.tools: list[dict] = []

    # ---------------------------------------------------------------- 底层
    def _send(self, payload: dict) -> None:
        if self.proc.stdin is None:
            raise MCPError("stdin 不可用")
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _read_line(self) -> dict:
        if self.proc.stdout is None:
            raise MCPError("stdout 不可用")
        line = self.proc.stdout.readline()
        if not line:
            err = ""
            if self.proc.stderr is not None:
                try:
                    err = self.proc.stderr.read()[:400]
                except Exception:  # noqa: BLE001
                    err = ""
            raise MCPError(f"对端无响应或已退出。stderr: {err}")
        line = line.strip()
        if not line:
            return {}
        try:
            return json.loads(line)
        except json.JSONDecodeError as exc:
            raise MCPError(f"对端输出非 JSON（stdout 被污染）：{line[:200]}") from exc

    def request(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        req: dict = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            req["params"] = params
        self._send(req)
        while True:
            msg = self._read_line()
            if not msg:
                continue
            if msg.get("id") != self._id:
                continue
            if "error" in msg:
                raise MCPError(f"{method} 失败：{msg['error']}")
            return msg.get("result", {})

    def notify(self, method: str, params: dict | None = None) -> None:
        msg: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)

    # ---------------------------------------------------------------- 协议
    def initialize(self) -> dict:
        result = self.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "pag", "version": "2.0"},
        })
        self.server_info = result
        self.notify("notifications/initialized")
        return result

    def list_tools(self) -> list[dict]:
        result = self.request("tools/list", {})
        self.tools = result.get("tools", [])
        return self.tools

    def call_tool(self, name: str, arguments: dict) -> dict:
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def close(self) -> None:
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            try:
                self.proc.kill()
            except Exception:  # noqa: BLE001
                pass
