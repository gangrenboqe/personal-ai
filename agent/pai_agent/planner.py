"""计划生成：3~6 步，落盘为可编辑的 plan.md。

P0 的「人驱点」：运行前停一次；本人可直接编辑 plan.md 末尾的 JSON 块。
"""
from __future__ import annotations

import json
from pathlib import Path

from . import templates

MAX_STEPS = 6


def build_plan(root: str | Path, task_id: int, template: str = "jd_compare") -> list[dict]:
    return templates.build_plan(template, task_id)


def render_plan_md(goal: str, steps: list[dict]) -> str:
    lines = [
        f"# 计划：{goal}",
        "",
        "> 运行前可编辑下方 ```json 块（改步骤/参数）；保存后回车继续。",
        "",
    ]
    for i, step in enumerate(steps, start=1):
        lines.append(f"{i}. `{step['tool']}` {json.dumps(step.get('args', {}), ensure_ascii=False)}")
        lines.append(f"   - 为什么：{step.get('why', '')}")
        if step.get("alternatives"):
            lines.append(f"   - 放弃：{step.get('alternatives')}")
    lines += ["", "```json", json.dumps(steps, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(lines)


def parse_plan_md(path: str | Path) -> list[dict] | None:
    text = Path(path).read_text(encoding="utf-8")
    start = text.find("```json")
    if start < 0:
        return None
    start = text.find("\n", start)
    end = text.find("```", start)
    if start < 0 or end < 0:
        return None
    try:
        steps = json.loads(text[start:end])
    except json.JSONDecodeError:
        return None
    if not isinstance(steps, list) or not steps:
        return None
    for step in steps:
        if not isinstance(step, dict) or "tool" not in step or "args" not in step:
            return None
    return steps
