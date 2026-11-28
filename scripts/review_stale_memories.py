#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""待复核清单（44 号工单）：把「该核没核」的记忆主动列出来，给人看。

背景：build_context_block() 只在某条记忆被**读到**时才提示「淡忘」；
没人读的记忆过期了也没人知道。本脚本反过来：定时扫一遍，主动举手。

判据（照抄 personal_ai/memory.py 的常量，不另立一套）：
  锚点 = verified_at，为空则用 written_at（与 _is_faded 完全同一口径）
  距今 > FADE_DAYS（90 天）→ 进清单

🔴 本脚本只读：
  - 数据库用 SQLite 只读 URI（mode=ro）打开，物理上写不进去
  - 不自动改记忆、不自动填 verified_at——核不核只能人来做

用法：
  python scripts/review_stale_memories.py                 # 默认 data/personal_ai.db
  python scripts/review_stale_memories.py --db 其它.db
  python scripts/review_stale_memories.py --limit 50 --json out.json
  PAI_DB_PATH=/path/to.db python scripts/review_stale_memories.py   # 与 MCP/服务同一套环境变量

输出：一条一行，含 path / kind / 最后确认时间 / 原文前 80 字 / 建议动作；最久未核的在前。
退出码：0 = 已列出（无论清单空不空）；2 = 库不存在或打不开（明确报错，不静默当成空清单）。
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from personal_ai.memory import FADE_DAYS  # noqa: E402  # 唯一来源：不复制常量，防漂移

SNIPPET_CHARS = 80          # 工单指定：原文前 80 字
DEFAULT_DB = ROOT / "data" / "personal_ai.db"


def _db_path(arg: str | None) -> Path:
    if arg:
        return Path(arg).expanduser()
    env = os.environ.get("PAI_DB_PATH", "").strip()
    return Path(env).expanduser() if env else DEFAULT_DB


def _age_days(anchor: str, now: datetime) -> int:
    """距今整日数。时间格式异常 → -1（调用方按「无法判定」处理，不硬算）。"""
    try:
        return (now - datetime.fromisoformat(str(anchor))).days
    except (TypeError, ValueError):
        return -1


def collect(db_path: Path, now: datetime | None = None) -> list[dict]:
    """返回待复核条目（最久未核在前）。只读打开；库不存在抛 FileNotFoundError。"""
    if not db_path.is_file():
        raise FileNotFoundError(f"数据库不存在：{db_path}")
    now = now or datetime.now()
    # mode=ro：从连接层保证只读（不是靠自觉不执行写语句）
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, path, kind, content, source, written_at, verified_at, expires_hint"
            " FROM memories WHERE deleted_at IS NULL AND superseded_by IS NULL"
            " ORDER BY COALESCE(verified_at, written_at) ASC"
        ).fetchall()
    finally:
        conn.close()

    out: list[dict] = []
    for r in rows:
        anchor = r["verified_at"] or r["written_at"]
        age = _age_days(anchor, now)
        expired_hint = bool(r["expires_hint"])
        if age <= FADE_DAYS and not expired_hint:
            continue
        reasons = []
        if age > FADE_DAYS:
            reasons.append(f"超过 {FADE_DAYS} 天未核（{age} 天）")
        if age < 0:
            reasons.append("时间字段无法解析，需人工确认")
        if expired_hint:
            reasons.append(f"过期提示已到：{r['expires_hint']}")
        out.append({
            "id": r["id"], "path": r["path"], "kind": r["kind"],
            "last_verified": r["verified_at"] or "从未核过",
            "anchor_used": "verified_at" if r["verified_at"] else "written_at",
            "anchor_value": anchor, "age_days": age,
            "snippet": str(r["content"]).replace("\n", " ")[:SNIPPET_CHARS],
            "reason": "；".join(reasons),
            "suggested_action": "核对后仍成立 → 调 memory_verify；已过时 → memory_str_replace 修正或 memory_delete 软删",
        })
    # 年龄未知的排最后（-1 不参与「最久」比较），其余按天降序
    out.sort(key=lambda x: (x["age_days"] < 0, -x["age_days"]))
    return out


def render(items: list[dict], db_path: Path) -> str:
    lines = [
        f"# 待复核清单 · {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"# 库：{db_path}（只读）· 判据：锚点=verified_at 否则 written_at，距今 > {FADE_DAYS} 天"
        " 或 expires_hint 已到",
        f"# 共 {len(items)} 条 —— 只列不改；核不核由人定",
    ]
    if not items:
        lines.append("（空：没有待复核的记忆）")
        return "\n".join(lines)
    for i, it in enumerate(items, 1):
        lines.append(
            f"{i:>3}. {it['path']}  [{it['kind']}]  最后确认={it['last_verified']}"
            f"  （锚点 {it['anchor_used']}={it['anchor_value']}，{it['age_days']} 天）"
        )
        lines.append(f"     原文：{it['snippet']}")
        lines.append(f"     原因：{it['reason']}")
        lines.append(f"     建议：{it['suggested_action']}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="列出超过 90 天未核 / 过期提示已到的记忆（只读）")
    ap.add_argument("--db", help="数据库路径（默认 data/personal_ai.db 或 PAI_DB_PATH）")
    ap.add_argument("--limit", type=int, default=0, help="只显示前 N 条（0 = 全部）")
    ap.add_argument("--json", help="同时把结果写成 JSON（便于差异对比）")
    args = ap.parse_args()

    db_path = _db_path(args.db)
    try:
        items = collect(db_path)
    except FileNotFoundError as e:
        print(str(e), file=sys.stderr)
        return 2
    except sqlite3.DatabaseError as e:
        print(f"数据库打不开或不是有效 SQLite：{db_path}（{e}）", file=sys.stderr)
        return 2

    shown = items[: args.limit] if args.limit > 0 else items
    print(render(shown, db_path))
    if args.limit and len(items) > len(shown):
        print(f"…… 其余 {len(items) - len(shown)} 条未显示（--limit {args.limit}）")
    if args.json:
        Path(args.json).write_text(
            json.dumps({"db": str(db_path), "fade_days": FADE_DAYS, "count": len(items),
                        "items": items}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        print(f"\n已写出 JSON：{args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
