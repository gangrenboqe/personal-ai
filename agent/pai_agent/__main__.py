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
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite 路径")
    args = parser.parse_args(argv)

    db_path = str(args.db)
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
