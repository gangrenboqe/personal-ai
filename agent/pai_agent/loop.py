"""计划 → 执行 → 观察 → 记录 → 自检 → 落盘（P1）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import backends, models, planner, registry, rubric, templates
from .tools import dispatch, files


def _build_prompt(goal: str, template: str, rules: list[dict]) -> str:
    lines = [
        "你是 PAI Agent（本地、可审计）。",
        f"任务：{goal}",
        f"模板：{template}",
    ]
    if rules:
        lines.append("已启用规则：")
        for rule in rules:
            lines.append(f"- {rule['text']}")
    else:
        lines.append("已启用规则：（无）")
    lines.append("冷记忆：默认不注入；需要时用 --cold-search 显式检索。")
    return "\n".join(lines)


def _model_label(model) -> str:
    return getattr(model, "model", None) or getattr(model, "name", "unknown")


def _approve(tool: str, args: dict, auto_approve: bool) -> tuple[bool, str]:
    if auto_approve:
        return True, "auto-approved"
    try:
        answer = input(f"批准 {tool} {json.dumps(args, ensure_ascii=False)}? [y/N] ").strip().lower()
    except EOFError:
        answer = ""
    return answer in ("y", "yes"), "human-approved" if answer in ("y", "yes") else "rejected"


def run_task(
    goal: str,
    root: str | Path,
    db_path: str,
    template: str = "jd_compare",
    auto_confirm: bool = True,
    auto_approve: bool = True,
    memory_name: str = "sqlite",
    model_name: str = "auto",
    protocol: str | None = None,
    is_demo: bool = False,
) -> dict:
    root = Path(root).resolve()
    mem = backends.create_memory(memory_name, db_path)
    mem.init()

    rules = mem.enabled_rules()
    prompt = _build_prompt(goal, template, rules)
    kind = f"demo:{template}" if is_demo else template
    task_id = mem.add_task(goal, kind=kind, prompt=prompt)
    mem.set_prompt(task_id, prompt)

    plan = planner.build_plan(root, task_id, template)
    if memory_name == "echo":
        out_prefix = f"workspace/outputs/echo_{task_id}"
    elif protocol:
        out_prefix = f"workspace/outputs/proto_{protocol}_{task_id}"
    else:
        out_prefix = f"workspace/outputs/{task_id}"
    if out_prefix != f"workspace/outputs/{task_id}":
        for step in plan:
            if step.get("tool") == "write_file":
                step["args"]["path"] = step["args"]["path"].replace(
                    f"workspace/outputs/{task_id}/", f"{out_prefix}/"
                )
    plan_md = planner.render_plan_md(goal, plan)
    (root / "workspace" / "plan.md").write_text(plan_md, encoding="utf-8")
    plan_saved = files.write_file(root, f"{out_prefix}/plan.md", plan_md)
    mem.add_artifact(task_id, plan_saved["path"], plan_saved["sha256"], "plan")

    if not auto_confirm:
        print("计划已写入：workspace/plan.md（可编辑末尾 JSON）")
        try:
            answer = input("回车继续；输入 q 取消：").strip().lower()
        except EOFError:
            answer = ""
        if answer == "q":
            mem.finish_task(task_id, "cancelled")
            return {"task_id": task_id, "cancelled": True, "memory": memory_name}
        edited = planner.parse_plan_md(root / "workspace" / "plan.md")
        if edited:
            plan = edited

    if protocol and model_name in ("auto", "scripted") and not models.has_key():
        model = models.ScriptedModel(plan, protocol)
    else:
        model = models.create_model(model_name, protocol or "native", plan)
    tool_schemas = [
        {
            "type": "function",
            "function": {
                "name": m["id"],
                "description": f"{m['type']} 插件 {m['id']}",
                "parameters": m["schema"],
            },
        }
        for m in registry.all_manifests("tool")
    ]

    write_steps = [
        (seq, step) for seq, step in enumerate(plan, start=1)
        if step.get("tool") == "write_file"
    ]
    exec_steps = [
        (seq, step) for seq, step in enumerate(plan, start=1)
        if step.get("tool") != "write_file"
    ]

    doc_texts: dict[str, str] = {}
    valid_citations: set[str] = set()
    step_ids: dict[int, int] = {}
    failed = None
    protocol_log: list[dict] = []
    history: list[dict] = []

    for seq, original_step in exec_steps:
        step = original_step
        if protocol:
            reply = None
            if isinstance(model, models.ScriptedModel):
                reply = model.propose_for_step(seq)
            else:
                reply = model.propose(goal, tool_schemas, history, next_step=step)
            parsed = models.parse_step(protocol, reply) if reply is not None else None
            if parsed is None:
                parsed = step
                note = "协议解析失败，回退固定计划"
                model_status = "degraded"
            else:
                note = "协议解析成功"
                model_status = "ok"
            model_label = _model_label(model)
            model_result = {
                "model": model_label,
                "ok": bool(reply),
                "parsed": bool(parsed) and note == "协议解析成功",
                "preview": str(reply)[:200],
                "protocol": protocol,
            }
            model_seq = 1000 + seq
            mid = mem.add_step(
                task_id, model_seq, f"model:{model.name}",
                {"protocol": protocol, "model": model_label},
                model_result, model_status,
            )
            mem.add_intent(
                mid,
                f"模型在协议 {protocol} 下提出第 {seq} 步；解析结果决定是否回退固定计划。",
                "放弃：固定计划直跑；会失去真实模型协议验证。",
            )
            step = {
                "tool": parsed.get("tool", step.get("tool")),
                "args": parsed.get("args", step.get("args")),
                "why": parsed.get("why") or step.get("why"),
                "alternatives": step.get("alternatives", ""),
            }
            protocol_log.append({
                "seq": seq, "protocol": protocol, "reply": str(reply)[:300], "note": note,
            })

        tool = step.get("tool", "")
        args = step.get("args", {})
        why = step.get("why", "")
        alternatives = step.get("alternatives", "")
        status = "ok"

        approved, approval_note = True, "not-required"
        manifest = registry.get(tool)
        permissions = manifest.get("permissions", []) if manifest else []
        if "write" in permissions or "network" in permissions:
            approved, approval_note = _approve(tool, args, auto_approve)
        if not approved:
            result = {"approved": False, "approval": approval_note}
            step_id = mem.add_step(task_id, seq, tool, args, result, "rejected")
            mem.add_intent(step_id, why or "未写理由", alternatives)
            mem.finish_task(task_id, "aborted", json.dumps({"passed": False, "rejected": True}, ensure_ascii=False))
            mem.add_learning(
                task_id, step_id, f"第 {seq} 步 {tool} 被拒绝执行",
                "人工未批准写文件/网络动作。", "危险动作前确认；拒绝即中止并留痕。",
            )
            return {
                "task_id": task_id, "plan_path": plan_saved["path"], "rows": [],
                "report": {"passed": False, "rejected": True}, "artifact": None,
                "doc_texts": {}, "valid_citations": set(), "prompt": prompt,
                "memory": memory_name, "protocol": protocol, "model": model.name,
            }

        try:
            if tool == "read_file":
                rel = args.get("path", "")
                text = files.read_file(root, rel)
                saved = mem.upsert_document(rel, text, source="workspace/inputs")
                doc_texts[Path(rel).name] = text
                result = {
                    "path": rel, "chars": len(text),
                    "sha256": saved["sha256"], "chunks": saved["chunks"],
                }
            elif tool == "search_docs":
                hits = mem.search_chunks(args.get("query", ""), int(args.get("top_k", 5)))
                result = {
                    "hits": len(hits),
                    "top": [
                        {"path": h["path"], "seq": h["seq"], "score": h["score"]}
                        for h in hits
                    ],
                }
            else:
                result = dispatch(tool, args, root, db_path)
        except Exception as exc:
            status = "failed"
            result = {"error": f"{type(exc).__name__}: {exc}"}
            failed = f"第 {seq} 步 {tool} 失败：{result['error']}"

        if protocol:
            result["protocol"] = protocol
            result["approval"] = approval_note
        elif approval_note != "not-required":
            result["approval"] = approval_note

        step_id = mem.add_step(task_id, seq, tool, args, result, status)
        step_ids[seq] = step_id
        mem.add_intent(step_id, why or "未写理由", alternatives)
        history.append({"tool": tool, "result": result})
        if status != "ok":
            break

    rows: list[dict] = []
    if failed is None and template == "jd_compare":
        for filename, text in doc_texts.items():
            rows.extend(templates.parse_jd(text, filename, mem, f"workspace/inputs/{filename}"))
        valid_citations = mem.all_citations()
        if not rows:
            failed = "没有解析到任何岗位行"

    if failed is None:
        if template == "jd_compare":
            report = rubric.check(template, rows, "", doc_texts, valid_citations)
        else:
            draft = templates.build_artifact(template, task_id, doc_texts, mem, {"passed": False})
            report = rubric.check(template, [], draft, doc_texts, mem.all_citations())
    else:
        report = {
            "passed": False, "rubric": template, "criteria": rubric.CRITERIA(template),
            "criteria_results": [], "rows": [], "failed_rows": [],
            "text_failures": [], "blocked_reason": failed or "没有可用于自检的内容",
        }

    artifact = None
    for seq, step in write_steps:
        args = step.get("args", {})
        if report["passed"]:
            approved, approval_note = _approve("write_file", args, auto_approve)
            if not approved:
                sid = mem.add_step(task_id, seq, "write_file", args,
                                   {"approved": False, "approval": approval_note}, "rejected")
                mem.add_intent(sid, step.get("why", ""), step.get("alternatives", ""))
                mem.finish_task(task_id, "aborted", json.dumps(report, ensure_ascii=False))
                return {
                    "task_id": task_id, "plan_path": plan_saved["path"], "rows": rows,
                    "report": report, "artifact": None, "doc_texts": doc_texts,
                    "valid_citations": valid_citations, "prompt": prompt,
                    "memory": memory_name, "protocol": protocol, "model": model.name,
                }
            text = templates.build_artifact(template, task_id, doc_texts, mem, report)
            summary = model.summarize(goal, text)
            model_label = _model_label(model)
            summary_result = {"model": model_label, "ok": bool(summary)}
            if protocol:
                summary_result["protocol"] = protocol
            sid = mem.add_step(
                task_id, 2000, f"model:{model.name}",
                {"protocol": protocol, "model": model_label},
                summary_result, "ok" if summary else "failed",
            )
            mem.add_intent(
                sid, "生成交付摘要；模型失败时回退抽取式并标注。",
                "放弃：不生成摘要；产物会少一句模型总结。",
            )
            if summary:
                text += f"\n> 摘要：{summary}\n"
            elif not getattr(model, "available", False):
                text += "\n> 摘要：回退抽取式（未配置 PAI_API_KEY，未调用模型）。\n"
            else:
                text += "\n> 摘要：模型调用失败，回退抽取式。\n"
            artifact = files.write_file(root, args.get("path", ""), text)
            mem.add_artifact(task_id, artifact["path"], artifact["sha256"], "report")
            mem.add_cold(task_id, f"{goal} -> {artifact['path']}")
            status = "ok"
            result = artifact
        else:
            status = "skipped"
            result = {
                "reason": "自检未过或前置步骤失败，拒绝交付",
                "failed_rows": report.get("failed_rows", []),
                "text_failures": report.get("text_failures", []),
            }
        step_id = mem.add_step(task_id, seq, "write_file", args, result, status)
        mem.add_intent(step_id, step.get("why", ""), step.get("alternatives", ""))

    final_status = "completed" if report["passed"] else "failed"
    mem.finish_task(task_id, final_status, json.dumps(report, ensure_ascii=False))

    if report["passed"]:
        mem.add_learning(
            task_id, None,
            "P1 固定计划只做一次缺失字段检索。",
            "模板计划没有按行回查「未核到」字段。",
            "P2 对每个「未核到」字段追加一次 search_docs，仍无结果才交付。",
        )
    else:
        if failed:
            mem.add_learning(task_id, None, failed, "工具执行失败或参数错误。",
                             "下次先校验路径与工具白名单。")
        for item in report.get("rows", []):
            if not item["passed"]:
                mem.add_learning(
                    task_id, None,
                    f"第 {item['row']} 行未过：" + "；".join(item["failed"]),
                    "字段缺原文或缺出处。",
                    "交付前对失败行补一次 read_file/search_docs 再重写。",
                )

    return {
        "task_id": task_id, "plan_path": plan_saved["path"], "rows": rows,
        "report": report, "doc_texts": doc_texts,
        "valid_citations": valid_citations, "artifact": artifact,
        "prompt": prompt, "memory": memory_name, "protocol": protocol,
        "model": model.name, "protocol_log": protocol_log,
    }


def deliberate_failure_demo(rows, doc_texts, valid_citations) -> dict:
    if len(rows) < 3:
        return {"passed": True, "rows": [], "failed_rows": [], "skipped": True}
    bad = [dict(row) for row in rows]
    bad[2]["citation"] = ""
    return rubric.check("jd_compare", bad, "", doc_texts, valid_citations)
