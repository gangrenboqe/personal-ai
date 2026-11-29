"""Memory 插件：sqlite（默认，持久）与 echo（进程内，演示可插）。"""
from __future__ import annotations

from pathlib import Path

from . import memory, registry

SQLITE_MANIFEST = {
    "id": "memory_sqlite",
    "type": "memory",
    "version": "2.0",
    "capabilities": ["tasks", "steps", "intents", "artifacts", "learnings", "fts5", "cold"],
    "permissions": ["local_disk"],
    "entry": "pai_agent.backends:SqliteMemory",
    "schema": {"type": "object", "properties": {"db_path": {"type": "string"}}},
}

ECHO_MANIFEST = {
    "id": "memory_echo",
    "type": "memory",
    "version": "1.0",
    "capabilities": ["tasks", "steps", "intents", "artifacts", "learnings", "in_memory"],
    "permissions": [],
    "entry": "pai_agent.backends:EchoMemory",
    "schema": {"type": "object", "properties": {}},
}

MEMORY_MANIFESTS = {"sqlite": SQLITE_MANIFEST, "echo": ECHO_MANIFEST}
for _m in MEMORY_MANIFESTS.values():
    registry.register(_m)


class SqliteMemory:
    name = "sqlite"

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def init(self) -> None:
        memory.init_db(self.db_path)

    def schema_version(self) -> int:
        return memory.schema_version(self.db_path)

    def add_task(self, goal, rubric_json="{}", kind="legacy", prompt=""):
        return memory.add_task(self.db_path, goal, rubric_json, kind, prompt)

    def set_prompt(self, task_id, prompt):
        memory.set_prompt(self.db_path, task_id, prompt)

    def finish_task(self, task_id, status, rubric_json=None):
        memory.finish_task(self.db_path, task_id, status, rubric_json)

    def add_step(self, task_id, seq, tool, args, result, status):
        return memory.add_step(self.db_path, task_id, seq, tool, args, result, status)

    def add_intent(self, step_id, why, alternatives=""):
        memory.add_intent(self.db_path, step_id, why, alternatives)

    def add_artifact(self, task_id, path, sha256, kind):
        memory.add_artifact(self.db_path, task_id, path, sha256, kind)

    def add_learning(self, task_id, step_id, what_failed, root_cause, proposed_rule):
        memory.add_learning(self.db_path, task_id, step_id, what_failed, root_cause, proposed_rule)

    def upsert_document(self, path, text, source=""):
        return memory.upsert_document(self.db_path, path, text, source)

    def search_chunks(self, query, top_k=5):
        return memory.search_chunks(self.db_path, query, top_k)

    def chunk_seq_for(self, path, needle):
        return memory.chunk_seq_for(self.db_path, path, needle)

    def all_citations(self):
        return memory.all_citations(self.db_path)

    def add_cold(self, task_id, text):
        memory.add_cold(self.db_path, task_id, text)

    def search_cold(self, query, top_k=5):
        return memory.search_cold(self.db_path, query, top_k)

    def pending_learnings(self):
        return memory.pending_learnings(self.db_path)

    def enable_rule(self, learning_id):
        return memory.enable_rule(self.db_path, learning_id)

    def enabled_rules(self):
        return memory.enabled_rules(self.db_path)

    def get_task(self, task_id):
        return memory.get_task(self.db_path, task_id)

    def latest_task_id(self):
        return memory.latest_task_id(self.db_path)

    def table_counts(self):
        return memory.table_counts(self.db_path)

    def find_demo_task(self, template="jd_compare", goal=""):
        return memory.find_demo_task(self.db_path, template, goal)

    def clean_demo(self):
        return memory.clean_demo(self.db_path)


class EchoMemory:
    """进程内后端：同一套方法，不落盘；用于替换演示。"""

    name = "echo"

    def __init__(self, db_path: str = "") -> None:
        self.db_path = db_path
        self.tasks: list[dict] = []
        self.steps: list[dict] = []
        self.intents: list[dict] = []
        self.artifacts: list[dict] = []
        self.learnings: list[dict] = []
        self.rules: list[dict] = []
        self.cold: list[dict] = []
        self.docs: dict[str, str] = {}
        self.chunks: dict[str, list[str]] = {}

    def init(self):
        return None

    def schema_version(self):
        return 2

    def add_task(self, goal, rubric_json="{}", kind="legacy", prompt=""):
        task_id = len(self.tasks) + 1
        self.tasks.append({
            "id": task_id, "goal": goal, "status": "running", "rubric_json": rubric_json,
            "created_at": memory._now_iso(), "archived_at": None, "kind": kind, "prompt": prompt,
        })
        return task_id

    def set_prompt(self, task_id, prompt):
        for task in self.tasks:
            if task["id"] == task_id:
                task["prompt"] = prompt

    def finish_task(self, task_id, status, rubric_json=None):
        for task in self.tasks:
            if task["id"] == task_id:
                task["status"] = status
                if rubric_json is not None:
                    task["rubric_json"] = rubric_json

    def add_step(self, task_id, seq, tool, args, result, status):
        import json
        step_id = len(self.steps) + 1
        self.steps.append({
            "id": step_id, "task_id": task_id, "seq": seq, "tool": tool,
            "args_json": json.dumps(args, ensure_ascii=False),
            "result_json": json.dumps(result, ensure_ascii=False), "status": status,
        })
        return step_id

    def add_intent(self, step_id, why, alternatives=""):
        self.intents.append({"step_id": step_id, "why": why, "alternatives": alternatives})

    def add_artifact(self, task_id, path, sha256, kind):
        self.artifacts.append({"task_id": task_id, "path": path, "sha256": sha256, "kind": kind})

    def add_learning(self, task_id, step_id, what_failed, root_cause, proposed_rule):
        self.learnings.append({
            "id": len(self.learnings) + 1, "task_id": task_id, "step_id": step_id,
            "what_failed": what_failed, "root_cause": root_cause,
            "proposed_rule": proposed_rule, "status": "pending",
        })

    def upsert_document(self, path, text, source=""):
        import hashlib
        self.docs[path] = text
        self.chunks[path] = memory.chunk_text(text)
        return {
            "doc_id": len(self.docs), "path": path,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "chunks": len(self.chunks[path]),
        }

    def search_chunks(self, query, top_k=5):
        terms = memory._terms(query)
        hits = []
        for path, chunks in self.chunks.items():
            for seq, text in enumerate(chunks, start=1):
                matched = [t for t in terms if t in text]
                if matched:
                    hits.append({
                        "path": path, "seq": seq, "text": text, "hit_terms": matched,
                        "score": round(len(matched) / max(1, len(terms)), 3), "rank": 0.0,
                    })
        hits.sort(key=lambda h: (-h["score"], h["path"], h["seq"]))
        return hits[:top_k]

    def chunk_seq_for(self, path, needle):
        for seq, text in enumerate(self.chunks.get(path, []), start=1):
            if needle in text:
                return seq
        return None

    def all_citations(self):
        return {
            f"{Path(path).name}#{seq}"
            for path, chunks in self.chunks.items()
            for seq in range(1, len(chunks) + 1)
        }

    def add_cold(self, task_id, text):
        self.cold.append({"task_id": task_id, "text": text})

    def search_cold(self, query, top_k=5):
        terms = memory._terms(query)
        hits = []
        for item in self.cold:
            matched = [t for t in terms if t in item["text"]]
            if matched:
                hits.append({"task_id": item["task_id"], "text": item["text"],
                             "score": round(len(matched) / max(1, len(terms)), 3), "matched": matched})
        hits.sort(key=lambda h: -h["score"])
        return hits[:top_k]

    def pending_learnings(self):
        return [l for l in self.learnings if l["status"] == "pending"]

    def enable_rule(self, learning_id):
        for learning in self.learnings:
            if learning["id"] == learning_id and learning["status"] == "pending":
                rule_id = len(self.rules) + 1
                self.rules.append({
                    "id": rule_id, "text": learning["proposed_rule"], "version": 1,
                    "enabled": 1, "source_task": learning["task_id"],
                })
                learning["status"] = "enabled"
                return rule_id
        return None

    def enabled_rules(self):
        return [r for r in self.rules if r["enabled"]]

    def get_task(self, task_id):
        task = next((t for t in self.tasks if t["id"] == task_id), None)
        if not task:
            return None
        steps = []
        for step in self.steps:
            if step["task_id"] == task_id:
                item = dict(step)
                intent = next((i for i in self.intents if i["step_id"] == step["id"]), {})
                item["why"] = intent.get("why")
                item["alternatives"] = intent.get("alternatives", "")
                steps.append(item)
        return {
            "task": task,
            "steps": steps,
            "artifacts": [a for a in self.artifacts if a["task_id"] == task_id],
            "learnings": [l for l in self.learnings if l["task_id"] == task_id],
        }

    def latest_task_id(self):
        return self.tasks[-1]["id"] if self.tasks else None

    def table_counts(self):
        return {
            "documents": len(self.docs), "chunks": sum(len(c) for c in self.chunks.values()),
            "tasks": len(self.tasks), "steps": len(self.steps), "intents": len(self.intents),
            "artifacts": len(self.artifacts), "learnings": len(self.learnings), "rules": len(self.rules),
        }

    def find_demo_task(self, template="jd_compare", goal=""):
        for task in reversed(self.tasks):
            if task["kind"] not in ("demo", f"demo:{template}"):
                continue
            if goal and task["goal"] != goal:
                continue
            if any('"protocol"' in s["result_json"] for s in self.steps if s["task_id"] == task["id"]):
                continue
            if task["status"] == "completed":
                return task["id"]
        return None

    def clean_demo(self):
        ids = {t["id"] for t in self.tasks if t["kind"] == "demo"}
        self.tasks = [t for t in self.tasks if t["id"] not in ids]
        self.steps = [s for s in self.steps if s["task_id"] not in ids]
        self.artifacts = [a for a in self.artifacts if a["task_id"] not in ids]
        self.learnings = [l for l in self.learnings if l["task_id"] not in ids]
        self.cold = [c for c in self.cold if c["task_id"] not in ids]
        return len(ids)


def create_memory(name: str, db_path: str):
    if name == "echo":
        return EchoMemory()
    return SqliteMemory(db_path)
