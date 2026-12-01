"""跨平台导出：把 PAG 的规则 / 工具 / 模型声明导出成别的平台能读的格式。

导出四份，覆盖"规则层 / 工具层 / 模型层"三条通用接口：

  1. AGENTS.md          —— 通用 agent 规则文件（Codex 及多数 agent IDE 自动读）
  2. CLAUDE.md          —— Claude Code 的规则文件
  3. mcp.json           —— MCP 客户端配置（任何支持 MCP 的客户端可直接连）
  4. agent_manifest.json —— 机器可读声明（规则+工具+模型+边界），供自定义适配器消费

⛔ 本模块只保证"格式正确、内容完整、可被解析"，**不保证在对方平台真实加载成功**——
那需要对方平台账号与环境，本机没有。哪些实测、哪些只是格式生成，写进 docs/PORTABILITY.md。
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from . import registry

EXPORT_VERSION = 1


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _load(db_path: str) -> dict:
    conn = _connect(db_path)
    try:
        rules = [dict(r) for r in conn.execute(
            "SELECT id, text, version, source_task FROM rules WHERE enabled = 1 ORDER BY id"
        )]
        cold = [dict(r) for r in conn.execute(
            "SELECT task_id, text FROM cold_memories ORDER BY id"
        )]
    finally:
        conn.close()
    tools = registry.all_manifests("tool")
    models = registry.all_manifests("model")
    return {"rules": rules, "cold": cold, "tools": tools, "models": models}


def _render_agents_md(data: dict) -> str:
    lines = [
        "# AGENTS.md · PAG 导出（自动生成）",
        "",
        f"> 生成时间：{time.strftime('%Y-%m-%dT%H:%M:%S')}",
        "> 来源：PAI Agent（本地可审计）。本文件是规则与边界的跨平台副本。",
        "",
        "## 硬规则（从 PAG rules 表导出，启用态）",
        "",
    ]
    if data["rules"]:
        for rule in data["rules"]:
            lines.append(f"- {rule['text']}")
    else:
        lines.append("- （本库没有启用态规则）")

    lines += [
        "",
        "## 可用工具",
        "",
        "| 工具 | 能力 | 权限 |",
        "|---|---|---|",
    ]
    for tool in data["tools"]:
        lines.append(
            f"| `{tool['id']}` | {', '.join(tool['capabilities'])} | "
            f"{', '.join(tool['permissions'])} |"
        )

    lines += [
        "",
        "## 边界（原样带过来，不许放宽）",
        "",
        "- 读不到就写「未核到」，⛔ 不许猜、不许用常识补。",
        "- 每条结论必须带出处 `[文件#片段号]`，片段号是 chunk seq 不是行号。",
        "- 审查方只读产物 + 判据 + 原始输入，⛔ 不读写方自述。",
        "- 写的人不审自己。",
        "",
        "## 复现",
        "",
        "```bash",
        "python -m pai_agent --demo",
        "python -m pai_agent --write-review",
        "python -m pai_agent --mcp-serve",
        "```",
        "",
    ]
    return "\n".join(lines)


def _render_claude_md(data: dict) -> str:
    # Claude Code 读 CLAUDE.md；内容与 AGENTS.md 同源，标题与提示语按对方习惯写。
    body = _render_agents_md(data)
    body = body.replace("# AGENTS.md · PAG 导出（自动生成）",
                        "# CLAUDE.md · PAG 导出（自动生成）", 1)
    body = body.replace("> 来源：PAI Agent（本地可审计）。本文件是规则与边界的跨平台副本。",
                        "> 来源：PAI Agent（本地可审计）。本文件供 Claude Code 读取；"
                        "规则与边界与 AGENTS.md 同源。", 1)
    return body


def _render_mcp_config(root: Path) -> dict:
    return {
        "mcpServers": {
            "pag": {
                "command": "python",
                "args": ["-m", "pai_agent.mcp_server_pag"],
                "cwd": "<你的仓库路径>/projects/pai-agent",
            }
        }
    }


def _render_manifest(data: dict, root: Path) -> dict:
    return {
        "manifest_version": EXPORT_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": {"name": "pai-agent", "root": "<仓库根>"},
        "rules": [rule["text"] for rule in data["rules"]],
        "tools": [
            {
                "id": tool["id"],
                "version": tool["version"],
                "capabilities": tool["capabilities"],
                "permissions": tool["permissions"],
                "schema": tool["schema"],
            }
            for tool in data["tools"]
        ],
        "models": [
            {"id": model["id"], "capabilities": model["capabilities"]}
            for model in data["models"]
        ],
        "memory": {
            "cold_count": len(data["cold"]),
            "note": "冷记忆正文不导出；源库可用 --cold-search 检索",
        },
        "transport": {
            "mcp_stdio": "python -m pai_agent.mcp_server_pag",
            "openai_compat": {"base_url_env": "PAI_BASE_URL",
                              "model_env": "PAI_MODEL",
                              "api_key_env": "PAI_API_KEY"},
        },
        "boundaries": [
            "只读本次输入材料，不做检索服务",
            "没有证据就弃答，不用常识补",
            "写方与审方分离，审查方不读写方自述",
        ],
    }


def _verify_agents_md(path: Path, data: dict) -> dict:
    text = path.read_text(encoding="utf-8")
    missing = [rule["text"] for rule in data["rules"] if rule["text"] not in text]
    missing_tools = [t["id"] for t in data["tools"] if f"`{t['id']}`" not in text]
    return {
        "file": path.name,
        "rules_expected": len(data["rules"]),
        "rules_present": len(data["rules"]) - len(missing),
        "tools_expected": len(data["tools"]),
        "tools_present": len(data["tools"]) - len(missing_tools),
        "passed": not missing and not missing_tools,
        "missing": missing + missing_tools,
    }


def _verify_mcp_config(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"file": path.name, "passed": False, "error": str(exc)}
    servers = payload.get("mcpServers", {})
    ok = "pag" in servers and servers["pag"].get("args") == ["-m", "pai_agent.mcp_server_pag"]
    return {"file": path.name, "servers": list(servers), "passed": ok}


def _verify_manifest(path: Path, data: dict) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"file": path.name, "passed": False, "error": str(exc)}
    checks = {
        "rules": len(payload.get("rules", [])) == len(data["rules"]),
        "tools": len(payload.get("tools", [])) == len(data["tools"]),
        "models": len(payload.get("models", [])) == len(data["models"]),
        "boundaries": len(payload.get("boundaries", [])) >= 3,
        "transport": "mcp_stdio" in payload.get("transport", {}),
    }
    return {"file": path.name, "checks": checks, "passed": all(checks.values())}


def _render_system_prompt(data: dict) -> str:
    """通用 system prompt：任何 LLM 都能直接吃。"""
    lines = [
        "你是一个本地可审计的个人 Agent。以下是你必须遵守的规则与可用工具。",
        "",
        "## 硬规则",
    ]
    for rule in data["rules"]:
        lines.append(f"- {rule['text']}")
    lines += ["", "## 可用工具"]
    for tool in data["tools"]:
        lines.append(f"- `{tool['id']}`：{', '.join(tool['capabilities'])}（权限：{', '.join(tool['permissions'])}）")
    lines += [
        "",
        "## 边界",
        "- 读不到就写「未核到」，不许猜、不许用常识补。",
        "- 每条结论必须带出处 `[文件#片段号]`；片段号是 chunk seq，不是行号。",
        "- 写的人不审自己；审查方只读产物、判据与原始输入。",
    ]
    return "\n".join(lines) + "\n"


def _render_cursorrules(data: dict) -> str:
    """Cursor 的 .cursorrules（纯文本规则）。"""
    lines = ["# PAG rules（从 pai-agent 导出，供 Cursor 读取）", ""]
    for rule in data["rules"]:
        lines.append(f"- {rule['text']}")
    lines += ["", "# 工具（通过 MCP 接入，见 mcp.json）"]
    for tool in data["tools"]:
        lines.append(f"- `{tool['id']}`")
    return "\n".join(lines) + "\n"


def _render_copilot(data: dict) -> str:
    """GitHub Copilot 的 .github/copilot-instructions.md。"""
    lines = [
        "# Copilot Instructions（从 pai-agent 导出）",
        "",
        "## 规则",
    ]
    for rule in data["rules"]:
        lines.append(f"- {rule['text']}")
    lines += [
        "",
        "## 工具使用",
        "本项目通过 MCP 暴露工具（`read_file` / `word_count`），配置见 `mcp.json`。完整工具清单：`get_time` / `http_get` / `list_dir` / `search_docs` / `write_file`。",
        "",
        "## 禁止",
        "- 不要在没有证据时下结论；读不到就写「未核到」。",
        "- 不要省略出处。",
    ]
    return "\n".join(lines) + "\n"


def _render_openai_tools(data: dict) -> dict:
    """OpenAI function calling 格式的工具声明（任何 OpenAI 兼容端点可用）。"""
    return {
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": tool["id"],
                    "description": f"PAG 工具 {tool['id']}（{', '.join(tool['capabilities'])}）",
                    "parameters": tool["schema"],
                },
            }
            for tool in data["tools"]
        ]
    }


def _verify_json_tools(path: Path, data: dict) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"file": path.name, "passed": False, "error": str(exc)}
    tools = payload.get("tools", [])
    ok = len(tools) == len(data["tools"]) and all(
        t.get("type") == "function" and t.get("function", {}).get("parameters")
        for t in tools
    )
    return {"file": path.name, "tools": len(tools), "passed": ok}


def export_all(db_path: str, out_dir: Path, root: Path) -> dict:
    started = time.perf_counter()
    data = _load(db_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    agents = out_dir / "AGENTS.md"
    claude = out_dir / "CLAUDE.md"
    mcp_cfg = out_dir / "mcp.json"
    manifest = out_dir / "agent_manifest.json"
    system_prompt = out_dir / "system_prompt.txt"
    cursorrules = out_dir / ".cursorrules"
    copilot = out_dir / "copilot-instructions.md"
    openai_tools = out_dir / "openai_tools.json"

    agents.write_text(_render_agents_md(data), encoding="utf-8")
    claude.write_text(_render_claude_md(data), encoding="utf-8")
    mcp_cfg.write_text(json.dumps(_render_mcp_config(root), ensure_ascii=False, indent=2),
                       encoding="utf-8")
    manifest.write_text(json.dumps(_render_manifest(data, root), ensure_ascii=False, indent=2),
                        encoding="utf-8")
    system_prompt.write_text(_render_system_prompt(data), encoding="utf-8")
    cursorrules.write_text(_render_cursorrules(data), encoding="utf-8")
    copilot.write_text(_render_copilot(data), encoding="utf-8")
    openai_tools.write_text(json.dumps(_render_openai_tools(data), ensure_ascii=False, indent=2),
                            encoding="utf-8")

    checks = [
        _verify_agents_md(agents, data),
        _verify_agents_md(claude, data),
        _verify_mcp_config(mcp_cfg),
        _verify_manifest(manifest, data),
        _verify_agents_md(system_prompt, data),
        _verify_agents_md(cursorrules, data),
        _verify_agents_md(copilot, data),
        _verify_json_tools(openai_tools, data),
    ]
    elapsed = round(time.perf_counter() - started, 3)
    return {
        "out_dir": str(out_dir),
        "counts": {
            "rules": len(data["rules"]),
            "tools": len(data["tools"]),
            "models": len(data["models"]),
            "cold": len(data["cold"]),
        },
        "files": [p.name for p in (agents, claude, mcp_cfg, manifest,
                                  system_prompt, cursorrules, copilot, openai_tools)],
        "checks": checks,
        "passed": all(item["passed"] for item in checks),
        "elapsed_s": elapsed,
    }
