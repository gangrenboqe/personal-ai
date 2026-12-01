"""迁移实验：把「规则 + 冷记忆 + 产物」从一个库迁到另一个环境。

只迁三样（能跨平台带走的东西）：
  1. rules（启用的规则）
  2. cold_memories（冷记忆）
  3. 一个产物文件（复制到目标 workspace）

⛔ 不迁：steps / intents / learnings / tasks 元数据 / documents / chunks / FTS 索引——
这些是本地审计链与索引，换平台后没有对应结构就会丢。**丢失项如实列出，不许写「无损失」。**

用法：
    python -m pai_agent --migrate-export out/migration_bundle.json
    python -m pai_agent --migrate-import out/migration_bundle.json --db data/target.db
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from . import backends


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def export_bundle(db_path: str, bundle_path: Path, root: Path,
                  artifact_kind: str = "report") -> dict:
    started = time.perf_counter()
    mem = backends.SqliteMemory(db_path)
    mem.init()

    conn = _connect(db_path)
    try:
        rules = [dict(r) for r in conn.execute(
            "SELECT id, text, version, enabled, source_task, created_at"
            " FROM rules WHERE enabled = 1 ORDER BY id"
        )]
        cold = [dict(r) for r in conn.execute(
            "SELECT id, task_id, text, created_at FROM cold_memories ORDER BY id"
        )]
    finally:
        conn.close()

    # 取最近一条 report 类产物（直接查表，不遍历 task——遍历会白跑上万次查询）
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT task_id, kind, path, sha256 FROM artifacts"
            " WHERE kind = ? ORDER BY id DESC LIMIT 1",
            (artifact_kind,),
        ).fetchone()
    finally:
        conn.close()
    latest_artifact = dict(row) if row else None
    if latest_artifact:
        src = root / latest_artifact["path"]
        latest_artifact["content"] = (
            src.read_text(encoding="utf-8") if src.is_file() else None
        )

    elapsed = round(time.perf_counter() - started, 3)
    bundle = {
        "bundle_version": 1,
        "source_db": str(db_path),
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "counts": {
            "rules": len(rules),
            "cold_memories": len(cold),
            "artifacts": 1 if latest_artifact else 0,
        },
        "rules": rules,
        "cold_memories": cold,
        "artifacts": [latest_artifact] if latest_artifact else [],
        "not_migrated": [
            "steps：本地审计链，目标环境无对应表",
            "intents：同上（why / alternatives）",
            "learnings：同上（失败与建议规则）",
            "tasks 元数据：goal / status / rubric_json",
            "documents / chunks / chunks_fts：全文索引，可重建但未迁",
        ],
        "elapsed_s": elapsed,
    }
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    return bundle


def import_bundle(bundle_path: Path, db_path: str, root: Path) -> dict:
    started = time.perf_counter()
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    mem = backends.SqliteMemory(db_path)
    mem.init()

    conn = _connect(db_path)
    imported = {"rules": 0, "cold_memories": 0, "artifacts": 0}
    errors: list[str] = []
    try:
        for rule in bundle.get("rules", []):
            try:
                conn.execute(
                    "INSERT INTO rules (text, version, enabled, source_task, created_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (rule["text"], rule.get("version", 1), 1,
                     rule.get("source_task"), rule.get("created_at", "")),
                )
                imported["rules"] += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"rule {rule.get('id')}: {exc}")
        for item in bundle.get("cold_memories", []):
            try:
                conn.execute(
                    "INSERT INTO cold_memories (task_id, text, created_at)"
                    " VALUES (?, ?, ?)",
                    (item["task_id"], item["text"], item.get("created_at", "")),
                )
                imported["cold_memories"] += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"cold {item.get('id')}: {exc}")
        conn.commit()
    finally:
        conn.close()

    for art in bundle.get("artifacts", []):
        content = art.get("content")
        if content is None:
            errors.append(f"artifact {art.get('path')} 内容为空，跳过")
            continue
        target = root / art["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        # 只复制文件不写元数据 = 目标库 artifacts 表为 0，计数器却报 1（复核 C-1 抓出）。
        # 这里补写元数据，让 imported 计数与目标库真实行数一致。
        conn = _connect(db_path)
        try:
            source_task_id = art.get("task_id")
            # 目标库没有对应 task 时建占位任务——否则 artifacts 行的 task_id 悬空，
            # `--show <task_id>` 查不到（复核残留小项）。占位任务 goal 写明来历。
            target_task_id = 0
            if source_task_id:
                row = conn.execute(
                    "SELECT 1 FROM tasks WHERE id = ?", (source_task_id,)
                ).fetchone()
                if row:
                    target_task_id = source_task_id
                else:
                    cur = conn.execute(
                        "INSERT INTO tasks (goal, status, rubric_json, kind, prompt, created_at)"
                        " VALUES (?, 'completed', '{}', 'migrated', '', ?)",
                        (f"迁移占位：源库 task {source_task_id} 的产物", time.strftime("%Y-%m-%dT%H:%M:%S")),
                    )
                    target_task_id = int(cur.lastrowid)
                    conn.commit()
            conn.execute(
                "INSERT INTO artifacts (task_id, path, sha256, kind) VALUES (?, ?, ?, ?)",
                (target_task_id, art["path"], art.get("sha256", ""),
                 art.get("kind", "report")),
            )
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"artifact meta {art.get('path')}: {exc}")
            continue
        finally:
            conn.close()
        imported["artifacts"] += 1

    elapsed = round(time.perf_counter() - started, 3)
    source_counts = bundle.get("counts", {})
    return {
        "imported": imported,
        "source_counts": source_counts,
        "match": {key: imported[key] == source_counts.get(key, 0) for key in imported},
        "not_migrated": bundle.get("not_migrated", []),
        "errors": errors,
        "elapsed_s": elapsed,
    }
