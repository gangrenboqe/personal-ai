# PAI Agent · P1

> **个人 Agent（本地、可审计、三协议降级）**：多工具、审批、Rubrics 自检、热冷记忆、任务模板、trace/replay、规则人审、Tool/Model/Memory 三类插件可插。

P1 在 P0 的「任务拆解 + 工具调用 + 执行日志 + 交付前自检」上，补了能力面与自适应面。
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

## 数据

- SQLite 单文件：`data/pai_agent.db`
- P0 的 8 张表：`documents` / `chunks`(+FTS5) / `tasks` / `steps` / `intents` / `artifacts` / `learnings` / `rules`
- P1 新增：`schema_version`、`cold_memories`；`tasks.prompt` / `tasks.kind` 由 migration 自动补
- 产物：`workspace/outputs/<task_id>/`，SHA-256 记在 `artifacts`

## 边界

- 本单不做 MCP、多智能体写审分离、浏览器/Computer Use/shell、云沙箱、PDF 解析。
- 默认离线；`http_get` 只允许 `PAI_HTTP_ALLOWLIST`（默认 `example.com`/`127.0.0.1`/`localhost`），且需审批。
- 本机当前没有可用模型 key：默认演示会显示「回退抽取式」；`--model openai_compat` 路径已接好但未做真模型实测。
- 不编造：读不到字段写「未核到」；每个结论有 `[文件#片段]`。
