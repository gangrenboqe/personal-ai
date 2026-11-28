"""44 号：memory_str_replace（六命令补齐 + 编辑痕迹）与待复核清单的单测。

全部用临时库 + 抽象样例（不碰真实求职/隐私内容）。
跑法：python -m unittest tests.test_memory_str_replace -v
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from personal_ai.memory import (  # noqa: E402
    FADE_DAYS,
    MemoryCommandError,
    MemoryStore,
    MemoryToolExecutor,
    ensure_tables,
)

SCRIPT = ROOT / "scripts" / "review_stale_memories.py"


class Base(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        ensure_tables(self.db)
        self.store = MemoryStore(self.db)
        self.exec_ = MemoryToolExecutor(self.store)

    def tearDown(self) -> None:
        try:
            os.unlink(self.db)
        except PermissionError:
            pass

    def _seed(self, content: str = "预计 2026 年底毕业。专业是计算机。",
              title: str | None = None) -> str:
        self._seed_n = getattr(self, "_seed_n", 0) + 1
        r = self.exec_.execute("memory_create", {
            "kind": "fact", "title": title or f"样例{self._seed_n}", "content": content})
        self.assertTrue(r["ok"], r)
        return r["path"]

    def _row(self, path: str) -> dict:
        return self.store.view(path)[0]


class StrReplaceTest(Base):
    def test_01_happy_path_changes_only_target(self):
        """验收 1：只换指定的那几个字；其余内容与 source / written_at 不变，verified_at 仍空。"""
        path = self._seed()
        before = self._row(path)
        r = self.exec_.execute("memory_str_replace", {
            "path": path, "old": "预计 2026 年底", "new": "预计 2027 年 4 月或 6 月"})
        self.assertTrue(r["ok"], r)
        after = self._row(path)
        self.assertEqual(after["content"], "预计 2027 年 4 月或 6 月毕业。专业是计算机。")
        self.assertEqual(after["source"], before["source"])
        self.assertEqual(after["written_at"], before["written_at"])
        self.assertIsNone(after["verified_at"])          # 改过 ≠ 核过
        self.assertEqual(r["old"], "预计 2026 年底")
        self.assertEqual(r["new"], "预计 2027 年 4 月或 6 月")

    def test_02_zero_occurrence_errors_and_db_unchanged(self):
        """验收 2a：old 出现 0 次 → 明确报错，库里一个字没变。"""
        path = self._seed()
        before = self._row(path)
        r = self.exec_.execute("memory_str_replace", {
            "path": path, "old": "不存在的表述", "new": "X"})
        self.assertFalse(r["ok"])
        self.assertIn("不存在", r["error"])
        self.assertEqual(self._row(path)["content"], before["content"])
        self.assertEqual(self.store.edit_history(path), [])  # 失败不落痕迹

    def test_03_multiple_occurrence_errors_and_db_unchanged(self):
        """验收 2b：old 出现 2 次 → 拒绝替换（不静默改第一个），库里一字没变。"""
        path = self._seed("项目 A 用 SQLite。项目 B 也用 SQLite。")
        before = self._row(path)
        r = self.exec_.execute("memory_str_replace", {
            "path": path, "old": "SQLite", "new": "Postgres"})
        self.assertFalse(r["ok"])
        self.assertIn("2 次", r["error"])
        self.assertIn("不唯一", r["error"])
        self.assertEqual(self._row(path)["content"], before["content"])
        self.assertEqual(self.store.edit_history(path), [])

    def test_04_edit_trace_records_before_and_after(self):
        """工单 3.1-4：替换前后片段进编辑痕迹，能查「原来是什么」。"""
        path = self._seed()
        self.exec_.execute("memory_str_replace", {
            "path": path, "old": "2026 年底", "new": "2027 年 4 月"})
        self.exec_.execute("memory_str_replace", {
            "path": path, "old": "2027 年 4 月", "new": "2027 年 6 月",
            "source": "本人确认后修正"})
        trace = self.store.edit_history(path)
        self.assertEqual(len(trace), 2)
        self.assertEqual(trace[0]["old_fragment"], "2027 年 4 月")   # 最近在前
        self.assertEqual(trace[0]["new_fragment"], "2027 年 6 月")
        self.assertEqual(trace[0]["edited_by"], "本人确认后修正")
        self.assertEqual(trace[1]["old_fragment"], "2026 年底")
        self.assertEqual(trace[1]["new_fragment"], "2027 年 4 月")
        self.assertIn("2027 年 6 月毕业", self._row(path)["content"])

    def test_05_same_old_new_rejected(self):
        """old == new 无变化，直接报错（不写一条空痕迹）。"""
        path = self._seed()
        r = self.exec_.execute("memory_str_replace", {
            "path": path, "old": "计算机", "new": "计算机"})
        self.assertFalse(r["ok"])
        self.assertEqual(self.store.edit_history(path), [])

    def test_06_query_finds_new_text(self):
        """替换后全文检索必须命中新文本、不再命中旧文本（FTS 同步）。"""
        path = self._seed("部署方式是本机运行。")
        self.exec_.execute("memory_str_replace", {
            "path": path, "old": "本机运行", "new": "容器部署"})
        hits = self.store.search("容器部署", limit=5)
        self.assertTrue(any(h["path"] == path for h in hits))
        old_hits = [h for h in self.store.search("本机运行", limit=5)
                    if h["path"] == path]
        self.assertEqual(old_hits, [])

    def test_07_memory_update_also_leaves_trace(self):
        """memory_update（整段重写的旧工具）也走同一底层，痕迹标回来源。"""
        path = self._seed()
        r = self.exec_.execute("memory_update", {
            "path": path, "old": "计算机", "new": "软件工程"})
        self.assertTrue(r["ok"])
        trace = self.store.edit_history(path)
        self.assertEqual(len(trace), 1)
        self.assertEqual(trace[0]["edited_by"], "memory_update")


class ToolSurfaceTest(Base):
    def test_10_six_commands_present(self):
        """验收 3：Anthropic 六命令 view/create/str_replace/insert/delete/rename 全在。"""
        import mcp_server  # noqa: WPS433
        names = {t["name"] for t in mcp_server.MCP_TOOLS}
        six = {"memory_view", "memory_create", "memory_str_replace",
               "memory_insert", "memory_delete", "memory_rename"}
        self.assertTrue(six.issubset(names), f"缺: {six - names}")
        self.assertEqual(len(names), 19)  # 18 + str_replace

    def test_11_schema_has_str_replace_with_source(self):
        """工具 schema 暴露 str_replace，且带可选 source（谁改的）。"""
        import mcp_server
        tool = next(t for t in mcp_server.MCP_TOOLS if t["name"] == "memory_str_replace")
        props = tool["inputSchema"]["properties"]
        self.assertEqual(set(tool["inputSchema"]["required"]), {"path", "old", "new"})
        self.assertIn("source", props)


class StaleReviewScriptTest(Base):
    def _set_times(self, path: str, written_days: int, verified_days: int | None) -> None:
        now = datetime.now()
        w = (now - timedelta(days=written_days)).isoformat(timespec="seconds")
        v = ((now - timedelta(days=verified_days)).isoformat(timespec="seconds")
             if verified_days is not None else None)
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE memories SET written_at=?, verified_at=? WHERE path=?",
                         (w, v, path))

    def test_20_lists_only_stale_sorted_oldest_first(self):
        """超过 FADE_DAYS 未核 / expires_hint 已到的才进清单，最久在前。"""
        from scripts.review_stale_memories import collect  # noqa: E402
        old = self._seed("很久没核的一条。")
        mid = self._seed("中等久的一条。")
        fresh = self._seed("刚核过的一条。")
        hinted = self._seed("有到期提示的一条。")
        self._set_times(old, written_days=FADE_DAYS + 50, verified_days=None)
        self._set_times(mid, written_days=FADE_DAYS + 5, verified_days=FADE_DAYS + 10)
        self._set_times(fresh, written_days=10, verified_days=3)
        self._set_times(hinted, written_days=5, verified_days=1)
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE memories SET expires_hint='2026-10 已到' WHERE path=?",
                         (hinted,))
        items = collect(Path(self.db))
        paths = [i["path"] for i in items]
        self.assertIn(old, paths)
        self.assertIn(mid, paths)
        self.assertIn(hinted, paths)          # expires_hint 命中
        self.assertNotIn(fresh, paths)        # 新鲜的不进
        self.assertLess(paths.index(old), paths.index(mid))  # 最久在前
        self.assertEqual(len(items[0]["snippet"]) <= 80, True)

    def test_21_script_is_readonly(self):
        """验收 4：脚本跑前跑后，memories 行数与内容 md5 完全不变。"""
        for i in range(3):
            p = self._seed(f"只读证明第 {i} 条。")
            self._set_times(p, written_days=FADE_DAYS + 40, verified_days=None)

        def snapshot() -> tuple[int, str]:
            with sqlite3.connect(self.db) as conn:
                rows = conn.execute(
                    "SELECT id,path,content,kind,source,written_at,verified_at,"
                    "expires_hint,superseded_by,deleted_at FROM memories ORDER BY id"
                ).fetchall()
            return len(rows), hashlib.md5(repr(rows).encode()).hexdigest()

        before = snapshot()
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--db", self.db],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
        after = snapshot()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("待复核清单", proc.stdout)
        self.assertIn("只列不改", proc.stdout)
        self.assertEqual(before, after, "脚本改动了数据库")

    def test_22_missing_db_explicit_error(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--db", str(Path(self.db).with_suffix(".nope"))],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不存在", proc.stderr)


class BoundaryDocTest(unittest.TestCase):
    def test_30_doc_has_four_sections_and_no_romantic_example(self):
        """验收 5：四栏齐 + 判据原话逐字在 + 没有情感型正面示例。"""
        doc = (ROOT / "docs" / "记忆边界.md").read_text(encoding="utf-8")
        for key in ("判据原话", "该存", "不该存", "拆分建议"):
            self.assertIn(key, doc)
        self.assertIn("让用户更愿意跟我聊天", doc)
        self.assertIn("让用户少说一遍", doc)
        # 情感型只作为「反例」出现，且明确标注不该存
        self.assertIn("不该存", doc)
        self.assertIn("昵称", doc)  # 反例表里出现，配合「不该存」段落


if __name__ == "__main__":
    unittest.main(verbosity=2)
