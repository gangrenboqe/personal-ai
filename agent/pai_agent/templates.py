"""三个任务模板：jd_compare / doc_digest / daily_scan。"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

TEMPLATES = {
    "jd_compare": {
        "goal": "对比 3 份岗位 JD，产出一张可交付的岗位对比表",
        "inputs": ["jd_aliyun.md", "jd_bytedance.md", "jd_kingdee.md"],
        "output": "jd_compare.md",
        "query": "薪资 学历 面试形式",
    },
    "doc_digest": {
        "goal": "对 jd_aliyun.md 做摘要 + 出处",
        "inputs": ["jd_aliyun.md"],
        "output": "doc_digest.md",
        "query": "公司 岗位 薪资",
    },
    "daily_scan": {
        "goal": "根据 daily_notes.md 生成日报骨架",
        "inputs": ["daily_notes.md"],
        "output": "daily_scan.md",
        "query": "今日完成 阻塞 明日计划",
    },
}


def _field(text: str, name: str) -> str:
    match = re.search(rf"(?m)^\s*{name}\s*[：:]\s*(.+?)\s*$", text)
    return match.group(1).strip() if match else ""


def build_plan(template: str, task_id: int) -> list[dict]:
    spec = TEMPLATES[template]
    steps = [
        {
            "tool": "list_dir",
            "args": {"path": "workspace/inputs"},
            "why": "先确认输入文件都在，避免计划基于不存在的文件。",
            "alternatives": "放弃：直接按记忆里的文件名读；风险是文件缺失时整轮白跑。",
        }
    ]
    for name in spec["inputs"]:
        steps.append({
            "tool": "read_file",
            "args": {"path": f"workspace/inputs/{name}"},
            "why": f"读取 {name}，提取本模板需要的字段。",
            "alternatives": "放弃：一次性读整个目录；P1 仍保持每步一个工具，便于审计。",
        })
    steps.append({
        "tool": "search_docs",
        "args": {"query": spec["query"], "top_k": 6},
        "why": "用 FTS5 再查一次关键字段，确认哪些只能写「未核到」。",
        "alternatives": "放弃：只靠 read_file 的整段文本；检索结果可作为字段缺失的二次证据。",
    })
    if template == "daily_scan":
        steps.append({
            "tool": "word_count",
            "args": {"path": "workspace/inputs/daily_notes.md"},
            "why": "统计日报输入的字数，验证新增工具无需改核心即可被任务调用。",
            "alternatives": "放弃：不做字数统计；这只是 P1 插件演示，不影响日报骨架。",
        })
    steps.append({
        "tool": "write_file",
        "args": {"path": f"workspace/outputs/{task_id}/{spec['output']}"},
        "why": "Rubrics 自检通过后落盘，产物带 SHA-256。",
        "alternatives": "放弃：先写再检；P1 规定自检不过不交付。",
    })
    return steps


def parse_jd(text: str, filename: str, mem, doc_path: str) -> list[dict]:
    company = _field(text, "公司") or "未核到"
    city_default = _field(text, "城市") or "未核到"
    degree_default = _field(text, "学历") or "未核到"
    interview_default = _field(text, "面试形式") or "未核到"

    parts = re.split(r"(?m)^##\s*岗位\s*\d*\s*$", text)
    blocks = [p for p in parts[1:] if p.strip()] or [text]
    rows = []
    for block in blocks:
        role = _field(block, "岗位")
        if not role:
            continue
        salary = _field(block, "薪资") or "未核到"
        degree = _field(block, "学历") or degree_default
        city = _field(block, "城市") or city_default
        interview = _field(block, "面试形式") or interview_default
        tech = _field(block, "技术面") or "未核到"
        seq = mem.chunk_seq_for(doc_path, role)
        citation = f"[{filename}#{seq}]" if seq else ""
        if "Agent" in role or "评测" in role:
            match = "高匹配（AI Agent / 评测方向）"
        elif "AI" in role:
            match = "中高匹配（AI 应用方向）"
        else:
            match = "待本人判断"
        rows.append({
            "company": company, "role": role, "salary": salary, "degree": degree,
            "city": city, "interview": interview, "tech": tech, "match": match,
            "doc": filename, "seq": seq, "citation": citation,
        })
    return rows


def build_artifact(template: str, task_id: int, doc_texts: dict[str, str], mem, report: dict) -> str:
    if template == "jd_compare":
        return _build_jd_table(task_id, doc_texts, mem, report)
    if template == "doc_digest":
        return _build_doc_digest(task_id, doc_texts, mem, report)
    return _build_daily_scan(task_id, doc_texts, mem, report)


def _build_jd_table(task_id: int, doc_texts: dict[str, str], mem, report: dict) -> str:
    rows: list[dict] = []
    for filename, text in doc_texts.items():
        rows.extend(parse_jd(text, filename, mem, f"workspace/inputs/{filename}"))
    lines = [
        "# 岗位对比表（PAI Agent P1）",
        "",
        f"- task：{task_id}",
        f"- 生成：{datetime.now().isoformat(timespec='seconds')}",
        "- 说明：匹配结论是关键词规则，不是模型判断；未核到的字段不猜。",
        "- 自检：Rubrics 逐行检查通过后才落盘。",
        "",
        "| 公司 | 岗位 | 薪资 | 学历 | 城市 | 面试形式 | 技术面考什么 | 匹配结论 | 原文出处 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            "| {company} | {role} | {salary} | {degree} | {city} | {interview}"
            " | {tech} | {match} | {citation} |".format(**row)
        )
    lines += ["", f"> 自检结果：{len(report.get('rows', []))} 行；"
                  + ("全部通过。" if report.get("passed") else f"未通过行：{report.get('failed_rows')}"), ""]
    return "\n".join(lines)


def _build_doc_digest(task_id: int, doc_texts: dict[str, str], mem, report: dict) -> str:
    filename = "jd_aliyun.md"
    text = doc_texts.get(filename, "")
    chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if c.strip()]
    meta = next((c for c in chunks if "城市：" in c), chunks[0] if chunks else "")
    strategy = next((c for c in chunks if "薪资：" in c), chunks[-1] if chunks else "")
    seq1 = mem.chunk_seq_for(f"workspace/inputs/{filename}", "城市：") or 1
    seq2 = mem.chunk_seq_for(f"workspace/inputs/{filename}", "薪资：") or seq1
    lines = [
        "# 文档摘要：jd_aliyun.md",
        "",
        f"- task：{task_id}",
        f"- 生成：{datetime.now().isoformat(timespec='seconds')}",
        "",
        "## 摘要",
    ]
    for seq, chunk in ((seq1, meta), (seq2, strategy)):
        snippet = chunk.replace("\n", " ")[:120]
        lines.append(f"- {snippet} [{filename}#{seq}]")
    lines += ["", "## 关键字段"]
    for name in ("公司", "城市", "学历", "面试形式"):
        value = _field(text, name) or "未核到"
        lines.append(f"- {name}：{value} [{filename}#{seq1}]")
    lines += [
        "",
        "## 出处",
        f"- [{filename}#{seq1}] 原文首段",
        f"- [{filename}#{seq2}] 原文次段",
        "",
        f"> 自检：{'通过' if report.get('passed') else '未通过'}。",
        "",
    ]
    return "\n".join(lines)


def _build_daily_scan(task_id: int, doc_texts: dict[str, str], mem, report: dict) -> str:
    filename = "daily_notes.md"
    text = doc_texts.get(filename, "")
    seq = mem.chunk_seq_for(f"workspace/inputs/{filename}", "今日完成") or 1
    done = _bullet(text, "今日完成")
    blocked = _bullet(text, "阻塞")
    tomorrow = _bullet(text, "明日计划")
    lines = [
        "# 日报骨架",
        "",
        f"- task：{task_id}",
        f"- 生成：{datetime.now().isoformat(timespec='seconds')}",
        "",
        "## 今日完成",
        f"- {done} [{filename}#{seq}]",
        "",
        "## 阻塞",
        f"- {blocked} [{filename}#{seq}]",
        "",
        "## 明日计划",
        f"- {tomorrow} [{filename}#{seq}]",
        "",
        f"> 自检：{'通过' if report.get('passed') else '未通过'}。",
        "",
    ]
    return "\n".join(lines)


def _bullet(text: str, key: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if key in line:
            return line.lstrip("- ").replace(f"{key}：", "").replace(f"{key}:", "").strip()
    return "未核到"
