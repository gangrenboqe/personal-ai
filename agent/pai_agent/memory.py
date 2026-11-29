"""PAI Agent · 8 张表 + FTS5。

P0 的数据自有：全部落在 `data/pai_agent.db` 一个文件里。
表：documents / chunks(+FTS5) / tasks / steps / intents / artifacts / learnings / rules。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    path    TEXT NOT NULL UNIQUE,
    sha256  TEXT NOT NULL,
    mtime   REAL NOT NULL,
    source  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chunks (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id  INTEGER NOT NULL,
    seq     INTEGER NOT NULL,
    text    TEXT NOT NULL,
    UNIQUE(doc_id, seq)
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text,
    doc_path UNINDEXED,
    seq UNINDEXED,
    tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    goal        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'running',
    rubric_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    archived_at TEXT,
    prompt      TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL DEFAULT 'legacy'
);

CREATE TABLE IF NOT EXISTS steps (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    seq         INTEGER NOT NULL,
    tool        TEXT NOT NULL,
    args_json   TEXT NOT NULL,
    result_json TEXT NOT NULL,
    status      TEXT NOT NULL,
    UNIQUE(task_id, seq)
);

CREATE TABLE IF NOT EXISTS intents (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    step_id      INTEGER NOT NULL,
    why          TEXT NOT NULL,
    alternatives TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS artifacts (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id  INTEGER NOT NULL,
    path     TEXT NOT NULL,
    sha256   TEXT NOT NULL,
    kind     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learnings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id       INTEGER NOT NULL,
    step_id       INTEGER,
    what_failed   TEXT NOT NULL,
    root_cause    TEXT NOT NULL,
    proposed_rule TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS rules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    text        TEXT NOT NULL,
    version     INTEGER NOT NULL DEFAULT 1,
    enabled     INTEGER NOT NULL DEFAULT 0,
    source_task INTEGER,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cold_memories (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    INTEGER NOT NULL,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);
"""

SCHEMA_VERSION = 2

TABLE_NAMES = (
    "documents", "chunks", "tasks", "steps",
    "intents", "artifacts", "learnings", "rules",
)

_SPLIT_RE = re.compile(r"[\s，。！？；：、（）【】《》“”‘’…—,.!?;:()<>{}\[\]\"'`~@#$%^&*+=|\\/]+")
_RUN_RE = re.compile(r"[A-Za-z0-9_.]+|[\u4e00-\u9fff]+")

_STOP = (
    "请问", "帮我", "告诉我", "查一下", "是多少", "多少", "什么", "谁", "哪个", "哪些",
    "哪天", "哪年", "多久", "哪家", "哪只", "哪类", "是否", "为什么", "怎么", "如何",
    "给出", "一下", "该", "这", "那", "吗", "呢", "的", "了", "是", "在", "有",
    "为", "与", "和", "及", "请",
)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _session(db_path: str):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


@contextmanager
def _ctx(db_path: str):
    yield from _session(db_path)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _current_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    if row and row[0] is not None:
        return int(row[0])
    table = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'"
    ).fetchone()
    return 1 if table else 0


def init_db(db_path: str) -> None:
    """建库 + 自动 migration。P0 的 8 张表数据原样保留。"""
    with _ctx(db_path) as conn:
        conn.executescript(SCHEMA)
        version = _current_version(conn)
        if version < 2:
            _migrate_v2(conn)
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (2,))
        elif not conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]:
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """v1 → v2：tasks 加 prompt/kind；新增 cold_memories。"""
    task_cols = _columns(conn, "tasks")
    if "prompt" not in task_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN prompt TEXT NOT NULL DEFAULT ''")
    if "kind" not in task_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN kind TEXT NOT NULL DEFAULT 'legacy'")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cold_memories ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " task_id INTEGER NOT NULL,"
        " text TEXT NOT NULL,"
        " created_at TEXT NOT NULL)"
    )


def schema_version(db_path: str) -> int:
    init_db(db_path)
    with _ctx(db_path) as conn:
        row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def chunk_text(text: str, max_chars: int = 500) -> list[str]:
    body = "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("#")
    )
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    out: list[str] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            out.append(para)
            continue
        buf = ""
        for sent in re.split(r"(?<=[。！？；])", para):
            if not sent:
                continue
            if len(buf) + len(sent) <= max_chars:
                buf += sent
            else:
                if buf:
                    out.append(buf.strip())
                buf = sent
        if buf.strip():
            out.append(buf.strip())
    return out


def _terms(query: str) -> list[str]:
    cleaned = query
    for word in sorted(_STOP, key=len, reverse=True):
        cleaned = cleaned.replace(word, " ")
    terms: list[str] = []
    seen: set[str] = set()
    for run in _RUN_RE.findall(cleaned):
        if re.fullmatch(r"[A-Za-z0-9_.]+", run):
            token = run.lower()
            if len(token) >= 2 and token not in seen:
                seen.add(token)
                terms.append(token)
            continue
        for i in range(max(1, len(run) - 1)):
            gram = run[i : i + 2]
            if gram and gram not in seen:
                seen.add(gram)
                terms.append(gram)
    return terms[:30]


def _fts_query(query: str) -> str:
    cleaned = query
    for word in sorted(_STOP, key=len, reverse=True):
        cleaned = cleaned.replace(word, " ")
    grams: list[str] = []
    for run in _RUN_RE.findall(cleaned):
        if re.fullmatch(r"[A-Za-z0-9_.]+", run):
            if len(run) >= 3:
                grams.append(run.lower())
            continue
        for i in range(max(0, len(run) - 2)):
            grams.append(run[i : i + 3])
    unique = list(dict.fromkeys(grams))[:60]
    return " OR ".join('"' + g.replace('"', '""') + '"' for g in unique)


# ---------- 文档 / 片段 ----------

def upsert_document(
    db_path: str, path: str, text: str, source: str = ""
) -> dict:
    init_db(db_path)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    mtime = Path(path).stat().st_mtime if Path(path).exists() else time.time()
    chunks = chunk_text(text)
    with _ctx(db_path) as conn:
        row = conn.execute("SELECT id FROM documents WHERE path = ?", (path,)).fetchone()
        if row:
            doc_id = row["id"]
            conn.execute(
                "DELETE FROM chunks_fts WHERE rowid IN"
                " (SELECT id FROM chunks WHERE doc_id = ?)",
                (doc_id,),
            )
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            conn.execute(
                "UPDATE documents SET sha256=?, mtime=?, source=? WHERE id=?",
                (digest, mtime, source, doc_id),
            )
        else:
            cur = conn.execute(
                "INSERT INTO documents (path, sha256, mtime, source) VALUES (?, ?, ?, ?)",
                (path, digest, mtime, source),
            )
            doc_id = int(cur.lastrowid or 0)
        for seq, chunk in enumerate(chunks, start=1):
            cur = conn.execute(
                "INSERT INTO chunks (doc_id, seq, text) VALUES (?, ?, ?)",
                (doc_id, seq, chunk),
            )
            conn.execute(
                "INSERT INTO chunks_fts (rowid, text, doc_path, seq) VALUES (?, ?, ?, ?)",
                (int(cur.lastrowid or 0), chunk, path, seq),
            )
    return {"doc_id": doc_id, "path": path, "sha256": digest, "chunks": len(chunks)}


def search_chunks(db_path: str, query: str, top_k: int = 5) -> list[dict]:
    init_db(db_path)
    terms = _terms(query)
    if not terms:
        return []
    candidates: dict[int, dict] = {}
    fts_q = _fts_query(query)
    with _ctx(db_path) as conn:
        if fts_q:
            rows = conn.execute(
                "SELECT rowid AS cid, text, doc_path, seq, bm25(chunks_fts) AS rank"
                " FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank LIMIT 50",
                (fts_q,),
            ).fetchall()
            for r in rows:
                candidates[r["cid"]] = dict(r)
        for term in terms:
            rows = conn.execute(
                "SELECT c.id AS cid, c.text, d.path AS doc_path, c.seq, 0.0 AS rank"
                " FROM chunks c JOIN documents d ON d.id = c.doc_id"
                " WHERE c.text LIKE ? LIMIT 50",
                (f"%{term}%",),
            ).fetchall()
            for r in rows:
                candidates.setdefault(r["cid"], dict(r))
    hits = []
    for item in candidates.values():
        text_lower = item["text"].lower()
        matched = [t for t in terms if t in text_lower]
        hits.append(
            {
                "path": item["doc_path"],
                "seq": item["seq"],
                "text": item["text"],
                "hit_terms": matched,
                "score": round(len(matched) / len(terms), 3),
                "rank": round(float(item["rank"]), 4),
            }
        )
    hits.sort(key=lambda h: (-h["score"], h["rank"], h["path"], h["seq"]))
    return hits[:top_k]


def all_citations(db_path: str) -> set[str]:
    init_db(db_path)
    with _ctx(db_path) as conn:
        rows = conn.execute(
            "SELECT d.path, c.seq FROM chunks c JOIN documents d ON d.id = c.doc_id"
        ).fetchall()
    return {f"{Path(r['path']).name}#{r['seq']}" for r in rows}


def chunk_seq_for(db_path: str, path: str, needle: str) -> int | None:
    init_db(db_path)
    with _ctx(db_path) as conn:
        row = conn.execute(
            "SELECT c.seq FROM chunks c JOIN documents d ON d.id = c.doc_id"
            " WHERE d.path = ? AND c.text LIKE ? ORDER BY c.seq LIMIT 1",
            (path, f"%{needle}%"),
        ).fetchone()
    return int(row["seq"]) if row else None


# ---------- 任务 / 步骤 / 意图 / 产物 / 教训 ----------

def add_task(
    db_path: str,
    goal: str,
    rubric_json: str = "{}",
    kind: str = "legacy",
    prompt: str = "",
) -> int:
    init_db(db_path)
    with _ctx(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO tasks (goal, status, rubric_json, created_at, kind, prompt)"
            " VALUES (?, 'running', ?, ?, ?, ?)",
            (goal, rubric_json, _now_iso(), kind, prompt),
        )
        return int(cur.lastrowid or 0)


def set_prompt(db_path: str, task_id: int, prompt: str) -> None:
    with _ctx(db_path) as conn:
        conn.execute("UPDATE tasks SET prompt=? WHERE id=?", (prompt, task_id))


def finish_task(
    db_path: str, task_id: int, status: str, rubric_json: str | None = None
) -> None:
    with _ctx(db_path) as conn:
        if rubric_json is None:
            conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
        else:
            conn.execute(
                "UPDATE tasks SET status=?, rubric_json=? WHERE id=?",
                (status, rubric_json, task_id),
            )


def add_step(
    db_path: str,
    task_id: int,
    seq: int,
    tool: str,
    args: dict,
    result: dict,
    status: str,
) -> int:
    import json

    with _ctx(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO steps (task_id, seq, tool, args_json, result_json, status)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                task_id,
                seq,
                tool,
                json.dumps(args, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False),
                status,
            ),
        )
        return int(cur.lastrowid or 0)


def add_intent(db_path: str, step_id: int, why: str, alternatives: str = "") -> None:
    with _ctx(db_path) as conn:
        conn.execute(
            "INSERT INTO intents (step_id, why, alternatives) VALUES (?, ?, ?)",
            (step_id, why, alternatives),
        )


def add_artifact(
    db_path: str, task_id: int, path: str, sha256: str, kind: str
) -> None:
    with _ctx(db_path) as conn:
        conn.execute(
            "INSERT INTO artifacts (task_id, path, sha256, kind) VALUES (?, ?, ?, ?)",
            (task_id, path, sha256, kind),
        )


def add_learning(
    db_path: str,
    task_id: int,
    step_id: int | None,
    what_failed: str,
    root_cause: str,
    proposed_rule: str,
) -> None:
    with _ctx(db_path) as conn:
        conn.execute(
            "INSERT INTO learnings"
            " (task_id, step_id, what_failed, root_cause, proposed_rule, status)"
            " VALUES (?, ?, ?, ?, ?, 'pending')",
            (task_id, step_id, what_failed, root_cause, proposed_rule),
        )


def latest_task_id(db_path: str) -> int | None:
    init_db(db_path)
    with _ctx(db_path) as conn:
        row = conn.execute("SELECT id FROM tasks ORDER BY id DESC LIMIT 1").fetchone()
    return int(row["id"]) if row else None


def get_task(db_path: str, task_id: int) -> dict | None:
    init_db(db_path)
    with _ctx(db_path) as conn:
        task = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not task:
            return None
        steps = conn.execute(
            "SELECT s.*, i.why, i.alternatives FROM steps s"
            " LEFT JOIN intents i ON i.step_id = s.id"
            " WHERE s.task_id=? ORDER BY s.seq",
            (task_id,),
        ).fetchall()
        artifacts = conn.execute(
            "SELECT * FROM artifacts WHERE task_id=? ORDER BY id", (task_id,)
        ).fetchall()
        learnings = conn.execute(
            "SELECT * FROM learnings WHERE task_id=? ORDER BY id", (task_id,)
        ).fetchall()
    return {
        "task": dict(task),
        "steps": [dict(r) for r in steps],
        "artifacts": [dict(r) for r in artifacts],
        "learnings": [dict(r) for r in learnings],
    }


def table_counts(db_path: str) -> dict:
    init_db(db_path)
    counts = {}
    with _ctx(db_path) as conn:
        for name in TABLE_NAMES:
            counts[name] = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
    return counts


# ---------- 冷记忆 ----------

def add_cold(db_path: str, task_id: int, text: str) -> None:
    with _ctx(db_path) as conn:
        conn.execute(
            "INSERT INTO cold_memories (task_id, text, created_at) VALUES (?, ?, ?)",
            (task_id, text, _now_iso()),
        )


def search_cold(db_path: str, query: str, top_k: int = 5) -> list[dict]:
    init_db(db_path)
    terms = _terms(query)
    if not terms:
        return []
    with _ctx(db_path) as conn:
        rows = conn.execute(
            "SELECT id, task_id, text, created_at FROM cold_memories ORDER BY id DESC"
        ).fetchall()
    hits = []
    for row in rows:
        text = row["text"]
        matched = [t for t in terms if t in text]
        if matched:
            hits.append(
                {
                    "id": row["id"],
                    "task_id": row["task_id"],
                    "text": text,
                    "matched": matched,
                    "score": round(len(matched) / len(terms), 3),
                }
            )
    hits.sort(key=lambda h: (-h["score"], -h["id"]))
    return hits[:top_k]


# ---------- 规则：候选 → 人审 → 启用 ----------

def pending_learnings(db_path: str) -> list[dict]:
    init_db(db_path)
    with _ctx(db_path) as conn:
        rows = conn.execute(
            "SELECT id, task_id, what_failed, root_cause, proposed_rule"
            " FROM learnings WHERE status='pending' ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def enable_rule(db_path: str, learning_id: int) -> int | None:
    init_db(db_path)
    with _ctx(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM learnings WHERE id=? AND status='pending'", (learning_id,)
        ).fetchone()
        if not row:
            return None
        cur = conn.execute(
            "INSERT INTO rules (text, version, enabled, source_task, created_at)"
            " VALUES (?, 1, 1, ?, ?)",
            (row["proposed_rule"], row["task_id"], _now_iso()),
        )
        conn.execute("UPDATE learnings SET status='enabled' WHERE id=?", (learning_id,))
        return int(cur.lastrowid or 0)


def list_rules(db_path: str) -> list[dict]:
    init_db(db_path)
    with _ctx(db_path) as conn:
        rows = conn.execute(
            "SELECT id, text, version, enabled, source_task FROM rules ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def enabled_rules(db_path: str) -> list[dict]:
    return [r for r in list_rules(db_path) if r["enabled"]]


# ---------- demo 幂等 ----------

def find_demo_task(
    db_path: str, template: str = "jd_compare", goal: str = ""
) -> int | None:
    init_db(db_path)
    with _ctx(db_path) as conn:
        base = (
            "SELECT id FROM tasks WHERE kind IN ('demo', ?) AND status='completed'"
            " AND id NOT IN (SELECT task_id FROM steps WHERE result_json LIKE '%\"protocol\":%')"
        )
        if goal:
            row = conn.execute(
                base + " AND goal=? ORDER BY id DESC LIMIT 1",
                (f"demo:{template}", goal),
            ).fetchone()
        else:
            row = conn.execute(
                base + " ORDER BY id DESC LIMIT 1",
                (f"demo:{template}",),
            ).fetchone()
    return int(row["id"]) if row else None


def clean_demo(db_path: str) -> int:
    init_db(db_path)
    with _ctx(db_path) as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM tasks WHERE kind='demo' OR kind LIKE 'demo:%'"
        )]
        for task_id in ids:
            conn.execute(
                "DELETE FROM intents WHERE step_id IN"
                " (SELECT id FROM steps WHERE task_id=?)",
                (task_id,),
            )
            for table in ("steps", "artifacts", "learnings", "cold_memories"):
                conn.execute(f"DELETE FROM {table} WHERE task_id=?", (task_id,))
            conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    return len(ids)
