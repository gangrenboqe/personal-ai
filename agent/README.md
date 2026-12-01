# PAI Agent · P2

> **本地可审计个人 Agent：MCP 双向、写审分离、模型/记忆/工具三类后端可替换，全链路可回放。**
> P1 能力（多工具、审批、Rubrics 自检、热冷记忆、任务模板、trace/replay、规则人审、三协议降级）全部保留。

P2 在 P1 上补了三件：MCP 双向、写审分离、跨平台导出 8 种格式。
本仓库默认离线；只有显式 `--model openai_compat` / 配置 `PAI_*` 时才调模型。

## 快速开始

```bash
cd projects/pai-agent

python -m pai_agent --demo                         # 默认 jd_compare；无 key 回退抽取式；重复运行复用 demo task
python -m pai_agent --clean --demo                 # 清掉 demo task 后重跑
python -m pai_agent --demo --template doc_digest   # 文档摘要 + 出处
python -m pai_agent --demo --template daily_scan   # 日报骨架（会调 word_count）
python -m pai_agent --demo --protocol text         # 三协议降级：text / json / native
python -m pai_agent --plugins                      # Tool / Model / Memory manifest
python -m pai_agent --rules review                 # pending learnings + enabled rules
python -m pai_agent --rules enable 1               # 人审后启用；下次任务 prompt 注入
python -m pai_agent --cold-search "岗位"            # 显式检索冷记忆（默认不注入）
python -m pai_agent --replay 3                     # 逐步回放：工具/参数/结果/intent
python -m pai_agent --schema                       # schema_version + 各表行数
python -m pai_agent --show 3                       # 计划、每步、自检、prompt
python -m pai_agent --task "..." --yes             # 自定义任务；--yes 自动批准

# P2 新增
python -m pai_agent --write-review                # 一条命令跑完整「写→审」，产出 write.md + review.json
python -m pai_agent --review 20                   # 单独审某任务的产物
python -m pai_agent --mcp-list "python ..\..\mcp_server.py"          # 连外部 MCP server 列工具
python -m pai_agent --mcp-call "python ..\..\mcp_server.py" memory_stats '{}'  # 调用并落 steps
python -m pai_agent --mcp-serve                   # 把 PAG 工具暴露成 MCP server
python -m pai_agent --migrate-export out/bundle.json
python -m pai_agent --migrate-import out/bundle.json --db data/target.db
python -m pai_agent --export-platform out/portable # 一次导出 8 种跨平台格式
```

**依赖：无。**只用 Python 标准库；真实模型复用 `personal_ai.config` / `personal_ai.providers`。

## P1 交付面

| 能力 | 实现 |
|---|---|
| 真实模型 | OpenAI-compatible；有 `PAI_API_KEY` 走模型，无 key 回退抽取式并在产物与输出标注 |
| 多工具 | `read_file` / `list_dir` / `search_docs` / `write_file` / `http_get` / `get_time` / `word_count` |
| 审批 | 写文件与 http 前确认；`--yes` 仅演示用；拒绝 → task=aborted、step=rejected、写 learning |
| Rubrics 可配置 | `rubrics/jd_compare.json` / `doc_digest.json` / `daily_scan.json`，判据不硬编码 |
| 热冷记忆 | 热=当前任务；冷=`cold_memories`，默认不进 prompt，`--cold-search` 显式取 |
| 任务模板 | `jd_compare` / `doc_digest` / `daily_scan`，各跑一次落 `workspace/outputs/<task_id>/` |
| 协议降级 | `native tool_calls` → `JSON 指令` → `纯文本 ReAct`；`--protocol text` 强制 |
| 插件 manifest | `--plugins` 列 Tool / Model / Memory 三类；工具自动发现，新增工具不改 `loop.py` |
| trace/replay | `--replay <task_id>` 逐步打印工具、参数、结果、intent |
| 规则人审 | `--rules review` → `--rules enable <id>`；启用后才注入下次 prompt |
| schema 版本化 | `schema_version` + 自动 migration；P0 的 8 张表数据保留 |
| 替换演示 | `--model mock/scripted/openai_compat`、`--memory sqlite/echo`；核心 loop 不变 |

## P2 交付面

| 能力 | 实现 |
|---|---|
| MCP 双向 | client 连外部 server（`--mcp-list` / `--mcp-call`）；server 暴露 `read_file` / `word_count`（`--mcp-serve`）；调用落 `steps` 可审计 |
| 写审分离 | `--write-review` 一条命令产出 `write.md` + `review.json`；审查方只读产物 + rubrics + 原始输入，**不读写方自述**；三轮对抗实测（合格通过 / 缺出处打回 / 无效片段号打回） |
| 迁移 | `--migrate-export/import`：规则 + 冷记忆 + 产物 + 元数据；**丢失项如实列**（steps/intents/learnings/tasks 元数据/索引）；无源 task 时建占位任务避免悬空 |
| 跨平台导出 | `--export-platform` 一次 8 种：`AGENTS.md` / `CLAUDE.md` / `.cursorrules` / `copilot-instructions.md` / `mcp.json` / `openai_tools.json` / `agent_manifest.json` / `system_prompt.txt`，每种结构校验 |
| 边界口径 | **工具层（MCP）与模型层（OpenAI 兼容）真通用、本机实测**；规则层是「格式通用、平台未验」——Claude Code / Cursor / Copilot 只生成格式，未在真实平台加载 |

详细实测数字与不支持的平台见 `docs/PORTABILITY.md` / `docs/REVIEW.md` / `docs/MIGRATION.md` / `docs/MCP.md`。

## 数据

- SQLite 单文件：`data/pai_agent.db`
- P0 的 8 张表：`documents` / `chunks`(+FTS5) / `tasks` / `steps` / `intents` / `artifacts` / `learnings` / `rules`
- P1 新增：`schema_version`、`cold_memories`；`tasks.prompt` / `tasks.kind` 由 migration 自动补
- 产物：`workspace/outputs/<task_id>/`，SHA-256 记在 `artifacts`

## 边界

- **不做**：浏览器 / Computer Use / shell / 云沙箱 / 多机并行 / 通用助手 / PDF 解析。
- 默认离线；`http_get` 只允许 `PAI_HTTP_ALLOWLIST`（默认 `example.com`/`127.0.0.1`/`localhost`），且需审批。
- 模型可用性：`cfp` 网关 11-29 实测可用（cfp 单条约 70s，延迟高不是额度问题）；本机无 key 时默认回退抽取式并在产物标注。
- 跨平台边界：MCP / OpenAI / manifest 三项本机实测；Claude Code / Cursor / Copilot 只做了格式生成，**未在真实平台加载**。Dify / Coze / Copilot Studio 私有格式需账号，不支持。
- 不编造：读不到字段写「未核到」；每个结论有 `[文件#片段]`，片段号是 chunk seq 不是行号。
- 审查方不读写方自述；写的人不审自己。
