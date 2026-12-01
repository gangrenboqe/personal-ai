"""命令行入口（P1）。

    python -m pai_agent --demo
    python -m pai_agent --task "..." --template doc_digest --yes
    python -m pai_agent --list
    python -m pai_agent --show 1
    python -m pai_agent --replay 1
    python -m pai_agent --rules review
    python -m pai_agent --rules enable 1
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import backends, loop, memory, models, registry, rubric, templates

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "data" / "pai_agent.db"


def _split_cmd(text: str) -> list[str]:
    """Windows 安全的分词：保留反斜杠、去掉外层引号。

    🔴 不能用默认的 shlex.split —— 它按 POSIX 规则把反斜杠当转义符，
    会把 Windows 路径里的目录分隔符吃掉，导致 Popen 直接 FileNotFoundError。
    这是 P2 复核 A-1 抓出的问题（表面像 shell 拆参数，实际是分词器吃路径）。
    """
    import shlex
    parts = shlex.split(text, posix=False)
    return [
        p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'") else p
        for p in parts
    ]


def _mem(db_path: str):
    mem = backends.SqliteMemory(db_path)
    mem.init()
    return mem


def _print_list(mem, task_id: int) -> None:
    data = mem.get_task(task_id)
    if not data:
        print(f"找不到 task {task_id}")
        return
    task = data["task"]
    print(f"task {task['id']} | status={task['status']} | kind={task.get('kind')} | {task['goal']}")
    print(f"created_at={task['created_at']} archived_at={task['archived_at']}")
    print(f"\nsteps: {len(data['steps'])}")
    for step in data["steps"]:
        result = step["result_json"]
        if len(result) > 160:
            result = result[:160] + "..."
        print(f"  {step['seq']}. {step['tool']} [{step['status']}] {result}")
    print(f"\nintents: {sum(1 for s in data['steps'] if s.get('why'))}")
    for step in data["steps"]:
        print(f"  {step['seq']}. why={step.get('why') or '（空）'}")
    print(f"\nartifacts: {len(data['artifacts'])}")
    for art in data["artifacts"]:
        print(f"  {art['kind']}: {art['path']} sha256={art['sha256']}")
    print(f"\nlearnings: {len(data['learnings'])}")
    for item in data["learnings"]:
        print(f"  - [{item['status']}] {item['what_failed']} | 建议：{item['proposed_rule']}")


def _print_show(mem, root: Path, task_id: int) -> None:
    data = mem.get_task(task_id)
    if not data:
        print(f"找不到 task {task_id}")
        return
    task = data["task"]
    print(f"# task {task['id']} | status={task['status']} | kind={task.get('kind')}")
    print(f"goal: {task['goal']}\n")
    print("## Prompt（含已启用规则）")
    print(task.get("prompt") or "（空）")
    print("\n## 冷记忆")
    print("默认不注入；`--cold-search <query>` 显式检索。\n")
    plan_path = root / "workspace" / "outputs" / str(task_id) / "plan.md"
    if plan_path.exists():
        print("## 计划")
        print(plan_path.read_text(encoding="utf-8"))
    print("## 每步结果")
    for step in data["steps"]:
        print(f"{step['seq']}. {step['tool']} [{step['status']}] args={step['args_json']}")
        print(f"   result={step['result_json']}")
    print("\n## 自检")
    try:
        report = json.loads(task["rubric_json"] or "{}")
    except json.JSONDecodeError:
        report = {}
    print(rubric.summary_text(report) if report else "（无自检记录）")


def _print_replay(mem, task_id: int) -> None:
    data = mem.get_task(task_id)
    if not data:
        print(f"找不到 task {task_id}")
        return
    print(f"# replay task {task_id} | {data['task']['goal']}")
    for step in data["steps"]:
        print(f"\nstep {step['seq']} | tool={step['tool']} | status={step['status']}")
        print(f"  args={step['args_json']}")
        print(f"  result={step['result_json']}")
        print(f"  why={step.get('why') or '（空）'}")


def _print_rules(mem) -> None:
    pending = mem.pending_learnings()
    rules = mem.enabled_rules()
    print(f"pending learnings: {len(pending)}")
    for item in pending:
        print(f"  #{item['id']} task={item['task_id']} {item['what_failed']}")
        print(f"     建议规则：{item['proposed_rule']}")
    print(f"enabled rules: {len(rules)}")
    for rule in rules:
        print(f"  #{rule['id']} v{rule['version']} {rule['text']}")


def cmd_demo(args, db_path: str) -> int:
    mem = _mem(db_path)
    template = args.template or "jd_compare"
    if args.clean:
        removed = mem.clean_demo()
        print(f"已清理 demo task：{removed} 个")
    if not args.clean and not args.protocol and template == "jd_compare" and args.memory == "sqlite":
        demo_id = mem.find_demo_task(template, templates.TEMPLATES[template]["goal"])
        if demo_id:
            data = mem.get_task(demo_id)
            print(f"demo 已存在：task {demo_id}（--clean 可重跑）")
            report = json.loads(data["task"]["rubric_json"] or "{}")
            print(rubric.summary_text(report))
            for art in data["artifacts"]:
                if art["kind"] == "report":
                    print(f"artifact: {art['path']} sha256={art['sha256']}")
            return 0

    result = loop.run_task(
        templates.TEMPLATES[template]["goal"],
        PROJECT_ROOT,
        db_path,
        template=template,
        auto_confirm=True,
        auto_approve=True,
        memory_name=args.memory,
        model_name=args.model,
        protocol=args.protocol,
        is_demo=True,
    )
    report = result["report"]
    print("== PAI Agent P1 · demo ==")
    print(f"task_id: {result['task_id']} | template: {template} | memory: {result['memory']}")
    model_label = result["model"]
    if model_label in ("extractive", "mock"):
        model_label = "回退抽取式（未配置 PAI_API_KEY，未调用模型）"
    elif model_label == "scripted":
        model_label = "离线协议模拟（未调用真实模型）"
    elif model_label == "openai_compat" and not models.has_key():
        model_label = "回退抽取式（未配置 PAI_API_KEY，未调用模型）"
    print(f"model: {model_label}")
    if args.protocol:
        print(f"protocol: {args.protocol}（模拟）")
    print(f"rows: {len(result['rows'])}")
    print(rubric.summary_text(report))
    if result.get("artifact"):
        art = result["artifact"]
        print(f"artifact: {art['path']} sha256={art['sha256']} bytes={art['bytes']}")
    else:
        print("artifact: 未交付（自检未过或未批准）")

    if template == "jd_compare" and result["rows"]:
        print("\n== 自检故意失败演示 ==")
        bad = loop.deliberate_failure_demo(
            result["rows"], result["doc_texts"], result["valid_citations"]
        )
        if bad.get("skipped"):
            print("（行数不足，跳过演示）")
        else:
            print(rubric.summary_text(bad))
            print("恢复：上面的正式产物仍是完整表格，未删除出处。")

    print(f"\n下一步：python -m pai_agent --list；python -m pai_agent --show {result['task_id']}")
    return 0 if report.get("passed") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pai_agent",
        description="PAI Agent P1：任务拆解 + 工具插件 + 审批 + Rubrics + 热冷记忆 + 三协议降级",
    )
    parser.add_argument("--demo", action="store_true", help="跑一次完整演示（幂等）")
    parser.add_argument("--task", metavar="GOAL", help="跑一个新任务（运行前停一次）")
    parser.add_argument("--template", choices=sorted(templates.TEMPLATES), default="jd_compare")
    parser.add_argument("--list", action="store_true", help="列出最近任务的日志")
    parser.add_argument("--show", type=int, metavar="TASK_ID", help="打印计划、每步结果、自检")
    parser.add_argument("--replay", type=int, metavar="TASK_ID", help="逐步回放")
    parser.add_argument("--rules", nargs="+", metavar="ACTION", help="review | enable <id>")
    parser.add_argument("--cold-search", metavar="QUERY", help="显式检索冷记忆")
    parser.add_argument("--schema", action="store_true", help="打印 schema 版本与各表行数")
    parser.add_argument("--plugins", action="store_true", help="列出 Tool/Model/Memory 插件 manifest")
    parser.add_argument("--protocol", choices=("native", "json", "text"), help="强制协议模式")
    parser.add_argument("--model", choices=("auto", "mock", "scripted", "openai_compat", "omniroute_cli"), default="auto")
    parser.add_argument("--memory", choices=("sqlite", "echo"), default="sqlite")
    parser.add_argument("--yes", action="store_true", help="自动批准写文件/网络动作（仅 demo/演示）")
    parser.add_argument("--clean", action="store_true", help="清理 demo task 后重跑")
    parser.add_argument("--mcp-list", metavar="SERVER_CMD", help="连外部 MCP server 列出工具")
    parser.add_argument("--mcp-call", nargs=3, metavar=("SERVER_CMD", "TOOL", "ARGS_JSON"),
                        help="连外部 MCP server 调一个工具，结果落 steps")
    parser.add_argument("--mcp-serve", action="store_true", help="把 PAG 工具暴露成 MCP server（stdio）")
    parser.add_argument("--review", type=int, metavar="TASK_ID",
                        help="对某任务的产物做独立审查（只读产物+rubrics+原始输入）")
    parser.add_argument("--review-product", metavar="PATH",
                        help="审查指定产物文件（配合 --review 使用）")
    parser.add_argument("--write-review", action="store_true",
                        help="一条命令跑完整「写→审」：writer 产出 → reviewer 独立判 → 两份产物落盘")
    parser.add_argument("--migrate-export", metavar="BUNDLE_JSON",
                        help="导出规则+冷记忆+一个产物到 bundle")
    parser.add_argument("--migrate-import", metavar="BUNDLE_JSON",
                        help="把 bundle 导入目标库（配合 --db）")
    parser.add_argument("--export-platform", metavar="OUT_DIR",
                        help="导出跨平台格式：AGENTS.md / CLAUDE.md / mcp.json / agent_manifest.json")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite 路径")
    args = parser.parse_args(argv)

    db_path = str(args.db)

    # MCP server 必须先于一切输出：stdout 只许 JSON
    if args.mcp_serve:
        from . import mcp_server_pag
        return mcp_server_pag.main()

    if args.write_review:
        from . import review as review_mod
        # 1) writer：跑一个 mission，产物落 write.md
        result = loop.run_task(
            "写→审演示：对比 3 份岗位 JD，产出一张可交付的岗位对比表",
            PROJECT_ROOT, db_path, template="jd_compare",
            auto_confirm=True, auto_approve=True,
            model_name="scripted", protocol=None, is_demo=True,
        )
        task_id = result["task_id"]
        writer_dir = PROJECT_ROOT / "workspace" / "outputs" / str(task_id)
        writer_artifact = None
        single = result.get("artifact")
        if single and single.get("path"):
            writer_artifact = PROJECT_ROOT / single["path"]
        if writer_artifact is None or not writer_artifact.is_file():
            print("writer 未产出可审产物")
            return 1
        write_md = writer_dir / "write.md"
        write_md.write_text(writer_artifact.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"[writer] {write_md}")

        # 2) reviewer：只读 write.md + rubrics + inputs
        report = review_mod.review_product(write_md, PROJECT_ROOT)
        review_json = writer_dir / "review.json"
        review_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[reviewer] {review_json}")
        print(review_mod.render(report))
        mem = _mem(db_path)
        used = {step["seq"] for step in mem.get_task(task_id)["steps"]}
        review_seq = max([9_000] + [s for s in used if s >= 9_000]) + 1
        mem.add_step(task_id, review_seq, "review:independent",
                     {"product": str(write_md), "template": report.get("template")},
                     {"passed": report.get("passed")}, "ok" if report.get("passed") else "failed")
        print(f"\n两份产物：{write_md.name} + {review_json.name}；审查 step={review_seq}")
        return 0 if report.get("passed") else 1

    if args.review is not None:
        from . import review as review_mod
        mem = _mem(db_path)
        data = mem.get_task(args.review)
        if not data:
            print(f"找不到 task {args.review}")
            return 1
        product = None
        if args.review_product:
            product = Path(args.review_product)
        else:
            for art in data["artifacts"]:
                if art["kind"] in ("report", "table", "doc_digest", "daily_scan"):
                    product = PROJECT_ROOT / art["path"]
                    break
        if product is None:
            print("该任务没有可审查的产物（artifacts 为空）；用 --review-product 指定路径")
            return 1
        report = review_mod.review_product(product, PROJECT_ROOT)
        out_dir = PROJECT_ROOT / "workspace" / "outputs" / str(args.review)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "review.json"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        # seq 必须避开已有记录（steps 有 UNIQUE(task_id, seq) 约束）
        used = {step["seq"] for step in data["steps"]}
        review_seq = max([9_000] + [s for s in used if s >= 9_000]) + 1
        step_id = mem.add_step(
            args.review, review_seq, "review:independent",
            {"product": str(product), "template": report.get("template")},
            {"passed": report.get("passed"), "criteria": [
                {"id": c["id"], "verdict": c["verdict"]} for c in report.get("criteria", [])
            ]},
            "ok" if report.get("passed") else "failed",
        )
        mem.add_intent(step_id,
                       "审查方只读产物、rubrics 与原始输入；不读写方自述，避免串通。",
                       "放弃：让写方自检后转述结论；那样等于自审。")
        from .tools import files as file_tools
        saved = file_tools.write_file(
            PROJECT_ROOT, f"workspace/outputs/{args.review}/review.json",
            out_path.read_text(encoding="utf-8"),
        )
        mem.add_artifact(args.review, saved["path"], saved["sha256"], "review")
        print(review_mod.render(report))
        print(f"\n审查记录已落库：task {args.review} 的 step {review_seq}；产物 {saved['path']}")
        return 0 if report.get("passed") else 1

    if args.export_platform:
        from . import portability
        report = portability.export_all(db_path, Path(args.export_platform), PROJECT_ROOT)
        print(f"out_dir: {report['out_dir']}")
        print(f"counts:  {report['counts']}")
        print(f"files:   {report['files']}")
        for item in report["checks"]:
            mark = "PASS" if item["passed"] else "FAIL"
            print(f"  [{mark}] {item['file']} {item.get('missing') or ''}")
        print(f"elapsed_s: {report['elapsed_s']}")
        return 0 if report["passed"] else 1

    if args.migrate_export:
        from . import migrate
        bundle = migrate.export_bundle(db_path, Path(args.migrate_export), PROJECT_ROOT)
        print(f"bundle: {args.migrate_export}")
        print(f"counts: {bundle['counts']}")
        print(f"not_migrated: {len(bundle['not_migrated'])} 项")
        print(f"elapsed_s: {bundle['elapsed_s']}")
        return 0

    if args.migrate_import:
        from . import migrate
        result = migrate.import_bundle(Path(args.migrate_import), db_path, PROJECT_ROOT)
        print(f"imported: {result['imported']}")
        print(f"source:   {result['source_counts']}")
        print(f"match:    {result['match']}")
        print(f"errors:   {result['errors'] or '无'}")
        print(f"elapsed_s: {result['elapsed_s']}")
        print("not_migrated:")
        for item in result["not_migrated"]:
            print(f"  - {item}")
        return 0 if all(result["match"].values()) else 1

    if args.mcp_list:
        import shlex
        from .mcp_client import MCPClient
        client = MCPClient(_split_cmd(args.mcp_list), cwd=str(PROJECT_ROOT))
        try:
            info = client.initialize()
            tools = client.list_tools()
            print(f"server: {info.get('serverInfo')}")
            print(f"tools: {len(tools)}")
            for tool in tools:
                print(f"  {tool['name']}")
        finally:
            client.close()
        return 0

    if args.mcp_call:
        import shlex
        from .mcp_client import MCPClient
        server_cmd, tool_name, args_json = args.mcp_call
        # 支持 @file.json：复杂 JSON 不经过 shell 引号（PowerShell 会把内层双引号吃掉）
        if args_json.startswith("@"):
            payload = json.loads(Path(args_json[1:]).read_text(encoding="utf-8"))
        else:
            payload = json.loads(args_json)
        mem = _mem(db_path)
        task_id = mem.add_task(f"MCP 调用：{tool_name}", kind="mcp")
        client = MCPClient(_split_cmd(server_cmd), cwd=str(PROJECT_ROOT))
        try:
            client.initialize()
            client.list_tools()
            result = client.call_tool(tool_name, payload)
            step_id = mem.add_step(
                task_id, 1, f"mcp:{tool_name}",
                {"server": server_cmd, "tool": tool_name, "arguments": payload},
                {"ok": True, "result": result}, "ok",
            )
            mem.add_intent(step_id,
                           f"通过 MCP 调用外部工具 {tool_name}；只做转发，不改返回值。",
                           "放弃：本地重写一个同名工具；会失去与外部 server 的一致性。")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            print(f"\ntask_id={task_id}（--show {task_id} 看审计链）")
        finally:
            client.close()
        return 0
    if args.demo:
        return cmd_demo(args, db_path)
    if args.task:
        result = loop.run_task(
            args.task, PROJECT_ROOT, db_path, template=args.template,
            auto_confirm=False, auto_approve=args.yes,
            memory_name=args.memory, model_name=args.model, protocol=args.protocol,
        )
        if result.get("cancelled"):
            print("已取消。")
            return 0
        print(rubric.summary_text(result["report"]))
        if result.get("artifact"):
            print(f"artifact: {result['artifact']['path']} sha256={result['artifact']['sha256']}")
        return 0 if result["report"].get("passed") else 1
    if args.list:
        mem = _mem(db_path)
        task_id = mem.latest_task_id()
        if task_id is None:
            print("还没有任务，先跑 --demo")
            return 1
        _print_list(mem, task_id)
        return 0
    if args.show is not None:
        _print_show(_mem(db_path), PROJECT_ROOT, args.show)
        return 0
    if args.replay is not None:
        _print_replay(_mem(db_path), args.replay)
        return 0
    if args.rules:
        mem = _mem(db_path)
        action = args.rules[0]
        if action == "review":
            _print_rules(mem)
            return 0
        if action == "enable" and len(args.rules) >= 2:
            rule_id = mem.enable_rule(int(args.rules[1]))
            if rule_id is None:
                print(f"learning {args.rules[1]} 不存在或不是 pending")
                return 1
            print(f"已启用 rule #{rule_id}；下次任务 prompt 会注入。")
            return 0
        print("用法：--rules review | --rules enable <learning_id>")
        return 2
    if args.cold_search:
        mem = _mem(db_path)
        hits = mem.search_cold(args.cold_search)
        print(f"冷记忆命中：{len(hits)}")
        for hit in hits:
            print(f"  task {hit['task_id']} score={hit['score']} {hit['text']}")
        return 0
    if args.schema:
        mem = _mem(db_path)
        counts = mem.table_counts()
        print(f"schema_version={mem.schema_version()}")
        for name, count in counts.items():
            print(f"  {name}: {count}")
        return 0
    if args.plugins:
        for kind in ("tool", "model", "memory"):
            print(f"[{kind}]")
            for manifest in registry.all_manifests(kind):
                print(f"  {manifest['id']} v{manifest['version']} "
                      f"capabilities={manifest['capabilities']} permissions={manifest['permissions']}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
