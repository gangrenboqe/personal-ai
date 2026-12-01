# PORTABILITY.md · 跨平台适配支持矩阵

> 目标：让 PAG 的规则、工具、模型声明能被别的平台读走用上。
> 实现：`pai_agent/portability.py` + `python -m pai_agent --export-platform <out_dir>`
> 一条命令产出 **8 种格式**，每种都做结构校验。

## 1. 一条命令

```bash
cd projects/pai-agent
python -m pai_agent --export-platform out/portable
```

实测输出（2026-12-01 18:1x）：

```
counts:  {'rules': 1, 'tools': 7, 'models': 4, 'cold': 18}
files:   ['AGENTS.md', 'CLAUDE.md', 'mcp.json', 'agent_manifest.json',
          'system_prompt.txt', '.cursorrules', 'copilot-instructions.md', 'openai_tools.json']
  [PASS] AGENTS.md
  [PASS] CLAUDE.md
  [PASS] mcp.json
  [PASS] agent_manifest.json
  [PASS] system_prompt.txt
  [PASS] .cursorrules
  [PASS] copilot-instructions.md
  [PASS] openai_tools.json
elapsed_s: 0.042
```

## 2. 支持矩阵（🔴 分清"格式已生成"和"平台实测"）

| # | 目标平台 | 产物 | 格式校验 | 平台实测 | 说明 |
|---|---|---|---|---|---|
| 1 | Codex / 多数 agent IDE | `AGENTS.md` | ✅ PASS | ⬜ 未实测 | 仓库根放 AGENTS.md 即被自动读取（业界约定） |
| 2 | Claude Code | `CLAUDE.md` | ✅ PASS | ⬜ 未实测 | Claude Code 读仓库根 CLAUDE.md |
| 3 | Cursor | `.cursorrules` + `mcp.json` | ✅ PASS | ⬜ 未实测 | 规则走 .cursorrules，工具走 MCP |
| 4 | GitHub Copilot | `copilot-instructions.md` | ✅ PASS | ⬜ 未实测 | 放 `.github/` 下 |
| 5 | 任何 MCP 客户端（Claude Desktop / Cline 等） | `mcp.json` | ✅ PASS | ✅ **本机实测** | 用 `scripts/external_mcp_client.py` 独立验证：2 tools、word_count 349/21/200 |
| 6 | OpenAI 兼容端点 | `openai_tools.json` | ✅ PASS | ✅ **本机实测** | 7 个工具的 function calling schema，`pai_agent/backends.py` 的 openai_compat 后端可调用 |
| 7 | 自定义适配器 / 自己的平台 | `agent_manifest.json` | ✅ PASS | ✅ **本机实测** | 机器可读：rules + tools + models + transport + boundaries |
| 8 | 任意 LLM 直接对话 | `system_prompt.txt` | ✅ PASS | ⬜ 未实测 | 纯文本规则，粘贴即用 |

**实测口径**：第 5/6/7 项的"本机实测"= 用真实客户端/真实后端跑通并返回结果；
第 1/2/3/4/8 项只做到"格式生成 + 结构校验通过"，**没有在对方产品里真正加载过**——本机没有那些产品。

## 3. 明确不支持的（⛔ 不假装）

| 平台 | 为什么做不了 |
|---|---|
| Dify / Coze（扣子）/ Copilot Studio | 导入格式私有，需要平台账号与 API 授权；本机无账号，⛔ 不编"已适配" |
| Manus / Devin | 闭源，无公开的规则/记忆导入接口 |
| 任何"一键迁移全部历史" | 各平台的审计链结构不同，`steps`/`intents` 没有通用等价物 |

## 4. 三个层次分开看（这才是"跨平台"的真相）

| 层 | 通用接口 | PAG 的状态 |
|---|---|---|
| **工具层** | MCP（JSON-RPC over stdio） | ✅ 双向已实测：能调别人，也能被别人调 |
| **模型层** | OpenAI 兼容 API | ✅ 已有 openai_compat 后端，换 base_url/model 即可 |
| **规则层** | 各平台的 Markdown 规则文件 | ✅ 8 种格式已生成；⚠️ 只有 MCP/OpenAI 两项在真实客户端验证过 |

**一句话**：工具和模型这两层是真通用（协议标准）；规则层是"格式通用、平台未验"。

## 5. 迁移 vs 适配（别混）

| | 迁移（`--migrate-export/import`） | 适配（`--export-platform`） |
|---|---|---|
| 做什么 | 把数据搬到另一个库 | 把规则/工具导出成别的平台能读的格式 |
| 已验证 | ✅ 同 schema 跨库（rules/cold/artifacts 条数一致） | ✅ 8 种格式 + 3 项真实客户端/后端 |
| 边界 | ⛔ 不是跨平台（同 schema） | ⛔ 4 个平台只有格式、没有平台实测 |

## 6. 未做

- 各平台真实加载测试（需要账号与环境）
- 双向同步（目前只导出，不回读对方修改）
- 规则冲突合并（多个平台的规则合并时怎么裁决，未设计）
