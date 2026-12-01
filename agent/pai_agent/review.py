"""写/审分离里的「审」角色。

核心约束（工单 55 第一节）：
- 只读三样：产物文件、rubrics/*.json、原始输入文件（workspace/inputs/）。
- ⛔ 不读写方的任何自述、聊天记录、计划说明、步骤日志。
- 每条判定必须带依据；依据为空视为无效判定。
- 判定结果落库，可回放。

用法：
    python -m pai_agent --review <task_id>
    python -m pai_agent --review <task_id> --review-product <任意产物路径>
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import rubric
from .memory import chunk_text

CITE_RE = re.compile(r"\[([^\[\]#]+)#(\d+)\]")
COLUMN_ALIASES = {
    "公司": "company",
    "岗位": "role",
    "薪资": "salary",
    "学历": "degree",
    "城市": "city",
    "面试形式": "interview",
    "技术面考什么": "tech",
    "匹配结论": "verdict",
    "原文出处": "citation",
}


def parse_markdown_table(text: str) -> list[dict]:
    """从 Markdown 里抽出第一张带表头的表，转成 rows（列名用英文别名）。"""
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
    if len(lines) < 3:
        return []
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    rows: list[dict] = []
    for line in lines[2:]:                       # 第 2 行是 |---|---|
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != len(header):
            continue
        row: dict = {}
        for name, cell in zip(header, cells):
            key = COLUMN_ALIASES.get(name, name)
            row[key] = cell
        # 从出处列反推 doc / 片段号——writer 的 rows 本来有 doc 字段，
        # 但我们只读 markdown，必须自己从 [文件名#片段号] 还原，否则 _check_row
        # 拿不到原文来源，会把所有字段误判成「与原文不一致」。
        match = CITE_RE.search(row.get("citation", ""))
        if match:
            row["doc"] = match.group(1)
            row["cite_index"] = match.group(2)
        rows.append(row)
    return rows


def _load_inputs(root: Path) -> dict[str, str]:
    """reviewer 自己读原始输入；这是公开材料，不是写方的自述。"""
    inputs = root / "workspace" / "inputs"
    texts: dict[str, str] = {}
    if not inputs.is_dir():
        return texts
    for path in sorted(inputs.glob("*.md")):
        texts[path.name] = path.read_text(encoding="utf-8")
    return texts


def _valid_citations(doc_texts: dict[str, str]) -> set[str]:
    """可接受引用的「文件名#片段号」集合。

    🔴 片段号是 **chunk seq**，不是行号——写方用的是 `memory.chunk_text()` 切出来的
    第 N 段。这里必须用同一套 chunker 复算，否则 `[file#5]`（文件只有 4 段、但有 21 行）
    会被行号判据放过。这是 P2 复核 B-1 抓出的缺陷，已修。
    """
    valid: set[str] = set()
    for name, text in doc_texts.items():
        for index in range(1, len(chunk_text(text)) + 1):
            valid.add(f"{name}#{index}")
    return valid


def review_product(product_path: Path, root: Path,
                   template: str = "jd_compare") -> dict:
    """对一份产物做独立审查，返回逐条判定。"""
    if not product_path.is_file():
        return {
            "passed": False,
            "error": f"产物不存在：{product_path}",
            "criteria": [],
        }
    text = product_path.read_text(encoding="utf-8")
    rows = parse_markdown_table(text)
    doc_texts = _load_inputs(root)
    valid = _valid_citations(doc_texts)

    if not rows:
        return {
            "passed": False,
            "error": "产物里没有可解析的表格（缺表头或无数据行）",
            "criteria": [],
            "product": str(product_path),
        }

    report = rubric.check(template, rows, text, doc_texts, valid)

    criteria = []
    for item in report["criteria_results"]:
        criteria.append({
            "id": item["id"],
            "label": item["label"],
            "verdict": "pass" if item["passed"] else "fail",
            "evidence": item["failures"] or ["逐行检查通过"],
        })

    # 额外一条独立检查：出处必须能被 reviewer 自己复算（行号在原文范围内）
    bad_citations: list[str] = []
    for index, row in enumerate(rows, start=1):
        citation = row.get("citation", "")
        match = CITE_RE.search(citation)
        if not match:
            bad_citations.append(f"第 {index} 行出处缺失或格式不对：{citation!r}")
            continue
        key = f"{match.group(1)}#{match.group(2)}"
        if key not in valid:
            bad_citations.append(f"第 {index} 行出处指向不存在的位置：{key}")
    criteria.append({
        "id": "citation_recomputable",
        "label": "出处可被审查方独立复算",
        "verdict": "pass" if not bad_citations else "fail",
        "evidence": bad_citations or [f"{len(rows)} 行出处全部可复算"],
    })

    passed = all(item["verdict"] == "pass" for item in criteria)
    return {
        "passed": passed,
        "product": str(product_path),
        "template": template,
        "rows": len(rows),
        "criteria": criteria,
        "reviewer_inputs": [
            "产物文件（只读）",
            f"rubrics/{template}.json",
            "workspace/inputs/*.md（原始材料）",
        ],
        "excluded": [
            "写方的计划说明",
            "写方的步骤日志",
            "写方的任何「已完成/已通过」自述",
        ],
    }


def render(report: dict) -> str:
    lines = [f"# 审查结论：{'通过' if report.get('passed') else '不通过'}"]
    if report.get("error"):
        lines.append(f"\n错误：{report['error']}")
        return "\n".join(lines)
    lines.append(f"\n产物：{report['product']}")
    lines.append(f"行数：{report['rows']}")
    lines.append("\n## 逐条判定")
    for item in report["criteria"]:
        mark = "PASS" if item["verdict"] == "pass" else "FAIL"
        lines.append(f"- [{mark}] {item['label']}")
        for evidence in item["evidence"]:
            lines.append(f"    · {evidence}")
    lines.append("\n## 审查输入范围")
    for item in report["reviewer_inputs"]:
        lines.append(f"- 读：{item}")
    for item in report["excluded"]:
        lines.append(f"- 不读：{item}")
    return "\n".join(lines)
