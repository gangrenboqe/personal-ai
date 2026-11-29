"""Model 插件 + 三协议编码/解析：native tool_calls → JSON 指令 → 纯文本 ReAct。

无 key 时默认 extractive（不调用模型）；--model scripted 用计划做离线协议模拟。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from personal_ai.config import Config
from personal_ai.providers import ChatMessage, create

from . import registry

MODEL_MANIFESTS = {
    "mock": {
        "id": "model_mock", "type": "model", "version": "1.0",
        "capabilities": ["offline"], "permissions": [],
        "entry": "pai_agent.models:ExtractiveModel",
        "schema": {"type": "object", "properties": {}},
    },
    "openai_compat": {
        "id": "model_openai_compat", "type": "model", "version": "1.0",
        "capabilities": ["chat", "tools", "stream"], "permissions": ["network"],
        "entry": "pai_agent.models:OpenAICompatModel",
        "schema": {"type": "object", "properties": {"base_url": {"type": "string"}, "model": {"type": "string"}}},
    },
    "scripted": {
        "id": "model_scripted", "type": "model", "version": "1.0",
        "capabilities": ["protocol_simulation"], "permissions": [],
        "entry": "pai_agent.models:ScriptedModel",
        "schema": {"type": "object", "properties": {}},
    },
    "omniroute_cli": {
        "id": "model_omniroute_cli", "type": "model", "version": "1.0",
        "capabilities": ["chat", "protocols"], "permissions": ["local_gateway"],
        "entry": "pai_agent.models:CliModel",
        "schema": {"type": "object", "properties": {"model": {"type": "string"}}},
    },
}
for _m in MODEL_MANIFESTS.values():
    registry.register(_m)


def has_key() -> bool:
    return bool(Config.from_env().api_key)


class ExtractiveModel:
    name = "extractive"
    available = False

    def __init__(self, protocol: str = "native") -> None:
        self.protocol = protocol

    def summarize(self, prompt: str, context: str) -> str:
        return "回退抽取式（未配置 PAI_API_KEY，未调用模型）"

    def propose(self, *args, **kwargs):
        return None


class OpenAICompatModel:
    name = "openai_compat"

    def __init__(self, protocol: str = "native") -> None:
        self.protocol = protocol
        cfg = Config.from_env()
        self.config = cfg
        self.provider = create("openai_compat", cfg)
        self.available = bool(cfg.api_key) and self.provider.is_configured()

    def summarize(self, prompt: str, context: str) -> str | None:
        if not self.available:
            return None
        messages = [
            ChatMessage(role="system", content="你是 PAI Agent 的交付摘要器，只输出一句中文总结，不编造。"),
            ChatMessage(role="user", content=f"{prompt}\n\n交付内容：\n{context[:4000]}"),
        ]
        resp = self.provider.complete(messages)
        return resp.content.strip() if resp.ok and resp.content.strip() else None

    def propose(self, task: str, tools: list[dict], history: list[dict], next_step: dict | None = None) -> str | dict | None:
        if not self.available:
            return None
        prompt = protocol_prompt(self.protocol, task, tools, history, next_step)
        messages = [
            ChatMessage(role="system", content="你是 PAI Agent，只按用户要求输出下一步工具调用。"),
            ChatMessage(role="user", content=prompt),
        ]
        if self.protocol == "native" and self.provider.supports_tools:
            resp = self.provider.complete(messages, tools=tools)
        else:
            resp = self.provider.complete(messages)
        if not resp.ok:
            return None
        return resp.content


class CliModel:
    """真实模型（经 omniroute CLI，内部处理认证；不读取/打印 key）。"""

    name = "omniroute_cli"
    available = True
    default_model = "cfp/deepseek-ai/deepseek-v4-flash-0731"
    _mjs = (
        Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules"
        / "omniroute" / "bin" / "omniroute.mjs"
    )

    def __init__(self, protocol: str = "native", model: str | None = None) -> None:
        self.protocol = protocol
        self.model = model or self.default_model

    def _chat(self, prompt: str, system: str = "") -> str:
        node = shutil.which("node") or "node"
        cmd = [
            node, str(self._mjs), "chat",
            "-m", self.model, "--no-history", "--stdin", "--max-tokens", "2000",
        ]
        if system:
            cmd += ["-s", system]
        retries = int(os.environ.get("AGENT_CASE_RETRIES", "3"))
        last = ""
        for attempt in range(retries + 1):
            proc = subprocess.run(
                cmd, input=prompt, text=True, encoding="utf-8", errors="replace",
                capture_output=True, timeout=240,
            )
            last = _clean_cli(proc.stdout) or _clean_cli(proc.stderr)
            if last and not any(code in last for code in ("502", "503", "504", "error")):
                return last
            if attempt < retries:
                time.sleep(2)
        return last

    def summarize(self, prompt: str, context: str) -> str | None:
        text = self._chat(
            f"{prompt}\n\n交付内容：\n{context[:4000]}",
            system="你是 PAI Agent 的交付摘要器，只输出一句中文总结，不编造。",
        )
        return text or None

    def propose(self, task: str, tools: list[dict], history: list[dict], next_step: dict | None = None) -> str:
        return self._chat(
            protocol_prompt(self.protocol, task, tools, history, next_step),
            system="你是 PAI Agent，只按用户要求输出下一步工具调用。",
        )


def _clean_cli(raw: str) -> str:
    raw = re.sub(r"\x1b\[[0-9;]*m", "", raw or "")
    drop = (
        "Loaded env", "STORAGE_ENCRYPTION_KEY", "node.exe :", "所在位置",
        "CategoryInfo", "FullyQualifiedErrorId", "+ ", "~~~",
    )
    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or any(token in stripped for token in drop):
            continue
        if re.match(r"^\[.*·.*tok\]$", stripped):
            continue
        lines.append(stripped)
    return "\n".join(lines).strip()


class ScriptedModel:
    """离线协议模拟：按计划逐步编码成 native/json/text，不联网。"""

    name = "scripted"
    available = True

    def __init__(self, plan: list[dict], protocol: str = "native") -> None:
        self.plan = plan
        self.protocol = protocol

    def summarize(self, prompt: str, context: str) -> str:
        return "离线协议模拟（未调用真实模型）"

    def propose_for_step(self, seq: int) -> str | dict:
        return encode_step(self.protocol, self.plan[seq - 1], seq)


def create_model(name: str, protocol: str = "native", plan: list[dict] | None = None):
    if name == "scripted":
        return ScriptedModel(plan or [], protocol)
    if name == "omniroute_cli":
        return CliModel(protocol)
    if name == "openai_compat":
        return OpenAICompatModel(protocol)
    if name == "auto" and has_key():
        return OpenAICompatModel(protocol)
    return ExtractiveModel(protocol)


def protocol_prompt(
    protocol: str,
    task: str,
    tools: list[dict],
    history: list[dict],
    next_step: dict | None = None,
) -> str:
    tool_lines = [
        f"- {t['function']['name']}: {json.dumps(t['function'].get('parameters', {}), ensure_ascii=False)}"
        for t in tools
    ]
    hist = "\n".join(f"{h.get('tool')} -> {str(h.get('result'))[:120]}" for h in history[-6:])
    hint = ""
    if next_step:
        hint = (
            "\n下一步固定为："
            + f"tool={next_step.get('tool')} args={json.dumps(next_step.get('args', {}), ensure_ascii=False)}"
            + "\n请原样使用该工具名与参数，只改变输出格式。"
        )
    if protocol == "json":
        shape = '{"tool":"工具名","args":{...},"why":"为什么"}'
        return (
            f"任务：{task}\n可用工具：\n" + "\n".join(tool_lines)
            + f"\n已完成：\n{hist}{hint}\n请只输出一个 JSON 对象，格式：{shape}"
        )
    if protocol == "text":
        return (
            f"任务：{task}\n可用工具：\n" + "\n".join(tool_lines)
            + f"\n已完成：\n{hist}{hint}\n请只输出三行：\nAction: 工具名\nAction Input: {{...}}\nWhy: ..."
        )
    shape = (
        '{"tool_calls":[{"id":"call_1","type":"function",'
        '"function":{"name":"工具名","arguments":"{\\"参数\\":\\"值\\"}"}}]}'
    )
    return (
        f"任务：{task}\n可用工具：\n" + "\n".join(tool_lines)
        + f"\n已完成：\n{hist}{hint}\n请只输出一个 OpenAI tool_calls JSON，格式：{shape}"
    )


def encode_step(protocol: str, step: dict, seq: int = 1):
    tool = step.get("tool", "")
    args = step.get("args", {})
    if protocol == "native":
        return {
            "tool_calls": [
                {
                    "id": f"call_{seq}",
                    "type": "function",
                    "function": {"name": tool, "arguments": json.dumps(args, ensure_ascii=False)},
                }
            ]
        }
    if protocol == "json":
        return json.dumps(
            {"tool": tool, "args": args, "why": step.get("why", "")}, ensure_ascii=False
        )
    return (
        f"Action: {tool}\n"
        f"Action Input: {json.dumps(args, ensure_ascii=False)}\n"
        f"Why: {step.get('why', '')}"
    )


def parse_step(protocol: str, reply) -> dict | None:
    if protocol == "native":
        if isinstance(reply, dict):
            calls = reply.get("tool_calls") or []
        else:
            try:
                calls = json.loads(reply).get("tool_calls") or []
            except (json.JSONDecodeError, TypeError):
                return None
        if not calls:
            return None
        call = calls[0]
        fn = call.get("function") or {}
        name = fn.get("name") or call.get("name", "")
        args = fn.get("arguments", call.get("arguments", {})) or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        return {"tool": name, "args": args, "why": ""}

    text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
    if protocol == "json":
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            obj = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
        return {
            "tool": obj.get("tool", ""),
            "args": obj.get("args", {}) or {},
            "why": obj.get("why", ""),
        }

    action = re.search(r"Action:\s*([A-Za-z0-9_]+)", text)
    body = re.search(r"Action Input:\s*(\{.*?\})", text, re.DOTALL)
    if not action or not body:
        return None
    try:
        args = json.loads(body.group(1))
    except json.JSONDecodeError:
        return None
    why = re.search(r"Why:\s*(.+)", text)
    return {"tool": action.group(1), "args": args, "why": why.group(1).strip() if why else ""}
