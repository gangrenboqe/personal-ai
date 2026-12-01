# CLAUDE.md · PAG 导出（自动生成）

> 生成时间：2026-12-01T18:13:26
> 来源：PAI Agent（本地可审计）。本文件供 Claude Code 读取；规则与边界与 AGENTS.md 同源。

## 硬规则（从 PAG rules 表导出，启用态）

- P1 对每个「未核到」字段再调一次 search_docs，仍无结果才交付。

## 可用工具

| 工具 | 能力 | 权限 |
|---|---|---|
| `get_time` | current_time |  |
| `http_get` | http_get | network |
| `list_dir` | list_directory | read |
| `read_file` | read_text | read |
| `search_docs` | fts5_search | read |
| `word_count` | text_stats |  |
| `write_file` | write_text | write |

## 边界（原样带过来，不许放宽）

- 读不到就写「未核到」，⛔ 不许猜、不许用常识补。
- 每条结论必须带出处 `[文件#片段号]`，片段号是 chunk seq 不是行号。
- 审查方只读产物 + 判据 + 原始输入，⛔ 不读写方自述。
- 写的人不审自己。

## 复现

```bash
python -m pai_agent --demo
python -m pai_agent --write-review
python -m pai_agent --mcp-serve
```
