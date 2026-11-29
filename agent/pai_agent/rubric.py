"""可配置 Rubrics：判据写在 rubrics/<template>.json，不硬编码。"""
from __future__ import annotations

import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUBRICS_DIR = PROJECT_ROOT / "rubrics"

_CITE_RE = re.compile(r"^\[(.+)#(\d+)\]$")
_CITE_ANY_RE = re.compile(r"\[[^\[\]#]+#\d+\]")


def load(template: str) -> dict:
    path = RUBRICS_DIR / f"{template}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def CRITERIA(template: str = "jd_compare") -> list[str]:
    return [c["label"] for c in load(template)["criteria"]]


def check(
    template: str,
    rows: list[dict],
    text: str,
    doc_texts: dict[str, str],
    valid_citations: set[str] | None = None,
) -> dict:
    valid_citations = valid_citations or set()
    spec = load(template)
    row_results = [
        {"row": i, "passed": True, "failed": []} for i in range(1, len(rows) + 1)
    ]
    text_failures: list[str] = []
    criteria_results = []

    for criterion in spec["criteria"]:
        ctype = criterion["type"]
        failures: list[str] = []

        if ctype.startswith("row_"):
            for index, row in enumerate(rows, start=1):
                failed = _check_row(criterion, row, doc_texts, valid_citations)
                if failed:
                    row_results[index - 1]["passed"] = False
                    row_results[index - 1]["failed"].extend(failed)
                    failures.extend(failed)
        elif ctype == "contains_all":
            for value in criterion.get("values", []):
                if value not in text:
                    failures.append(f"缺少：{value}")
                    text_failures.append(f"缺少：{value}")
        elif ctype == "min_citations":
            count = len(_CITE_ANY_RE.findall(text))
            if count < int(criterion.get("n", 1)):
                failures.append(f"引用不足：{count} < {criterion.get('n')}")
                text_failures.append(f"引用不足：{count} < {criterion.get('n')}")
        else:
            failures.append(f"未知判据类型：{ctype}")

        criteria_results.append(
            {
                "id": criterion["id"],
                "label": criterion["label"],
                "passed": not failures,
                "failures": failures,
            }
        )

    failed_rows = [r["row"] for r in row_results if not r["passed"]]
    return {
        "passed": not failed_rows and not text_failures,
        "rubric": template,
        "criteria": [c["label"] for c in spec["criteria"]],
        "criteria_results": criteria_results,
        "rows": row_results,
        "failed_rows": failed_rows,
        "text_failures": text_failures,
    }


def _check_row(
    criterion: dict,
    row: dict,
    doc_texts: dict[str, str],
    valid_citations: set[str],
) -> list[str]:
    ctype = criterion["type"]
    doc = row.get("doc", "")
    source = doc_texts.get(doc, "")
    failed: list[str] = []

    if ctype == "row_in_source":
        for field in criterion.get("fields", []):
            value = (row.get(field) or "").strip()
            if not value or value not in source:
                failed.append(f"{field} 与原文不一致")
    elif ctype == "row_digits_or_na":
        value = (row.get(criterion.get("field", "")) or "").strip()
        if value != "未核到" and not re.search(r"\d", value):
            failed.append("薪资既没有数字，也没有写「未核到」")
    elif ctype == "row_in_source_or_na":
        for field in criterion.get("fields", []):
            value = (row.get(field) or "").strip()
            if not value:
                failed.append(f"{field} 为空")
            elif value != "未核到" and value not in source:
                failed.append(f"{field} 没有原文依据")
    elif ctype == "row_citation":
        citation = (row.get("citation") or "").strip()
        match = _CITE_RE.match(citation)
        if not match:
            failed.append("缺出处")
        else:
            key = f"{match.group(1)}#{match.group(2)}"
            if valid_citations and key not in valid_citations:
                failed.append("出处不存在")
    else:
        failed.append(f"未知行判据：{ctype}")
    return failed


def summary_text(report: dict) -> str:
    n_rows = len(report.get("rows", []))
    n_criteria = len(report.get("criteria", []))
    if report.get("passed"):
        if n_rows:
            return f"自检通过：{n_rows} 行 × {n_criteria} 条判据全部通过。"
        return f"自检通过：{n_criteria} 条判据全部通过。"
    lines = []
    if report.get("failed_rows"):
        lines.append(f"自检未过：失败行 {report['failed_rows']}，拒绝交付。")
    else:
        lines.append("自检未过：拒绝交付。")
    for item in report.get("rows", []):
        if not item["passed"]:
            lines.append(f"- 第 {item['row']} 行：" + "；".join(item["failed"]))
    for failure in report.get("text_failures", []):
        lines.append(f"- {failure}")
    return "\n".join(lines)
