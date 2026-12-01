# MCP.md · 双向接入说明

> 实现：`pai_agent/mcp_client.py`（客户端）+ `pai_agent/mcp_server_pag.py`（服务端）
> 协议：JSON-RPC 2.0 over stdio，每条消息一行 JSON，`\n` 结尾。
> 🔴 stdout 只输出 JSON，调试一律走 stderr。

## 1. 客户端（PAG 调别人的工具）

### 1.1 可复制命令

```bash
cd projects/pai-agent
python -m pai_agent --mcp-list "python ..\..\mcp_server.py"
```

实测输出（2026-12-01 12:5x）：

```
server: {'name': 'personal-ai-memory', 'version': '2.0.0'}
tools: 19
  memory_create
  memory_search
  ...
```

### 1.2 调一个工具并落审计链

**PowerShell / CMD（推荐，已验证可复制）**：

```powershell
# 简单参数：空对象
python -m pai_agent --mcp-call "python ..\..\mcp_server.py" memory_stats '{}'
```

**带内层引号的 JSON——用 @文件，别直接写**：

```powershell
# 1) 先把参数写进文件（.NET 写法保证无 BOM；⛔ 别用 python -c，" 会被 shell 吃掉）
$json = '{"query": "HANDOFF"}'
[System.IO.File]::WriteAllText("$PWD\out\args.json", $json, (New-Object System.Text.UTF8Encoding($false)))
# 2) 用 @ 前缀读文件
python -m pai_agent --mcp-call "python ..\..\mcp_server.py" journal_search "@out/args.json"
```

实测返回（`@out/args.json`）：

```json
{"ok": true, "query": "HANDOFF", "scanned_files": 62, "total_hits": 10, "elapsed_s": 0.042}
```

🔴 **为什么不能用 `"{\"query\": \"HANDOFF\"}"` 直接传**：PowerShell 会把内层双引号吃掉，
Python 收到 `{query: HANDOFF}`，报 `JSONDecodeError`。这不是实现的问题，是 shell 引号规则——
所以给 `@文件` 这条可靠路径。

⚠️ **还有一个容易误判的坑**：`--mcp-call` 的命令串分词器**不能用默认 `shlex.split`**——
它按 POSIX 规则把 `\` 当转义符，`<盘符>:\Users\...` 会被切成 `C:Users...`，报
`FileNotFoundError: [WinError 2]`。已改用 `shlex.split(..., posix=False)` 并去外层引号
（`_split_cmd()`），PowerShell 与 bash 都验证过。

审计链（`--show <task_id>` 可查）：

```
1. mcp:journal_search [ok]
   args={"server": "...mcp_server.py", "tool": "journal_search", "arguments": {"query": "HANDOFF"}}
   result={"ok": true, "scanned_files": 62, "total_hits": 10}
```

## 2. 服务端（别人调 PAG 的工具）

### 2.1 启动

```bash
cd projects/pai-agent
python -m pai_agent --mcp-serve
```

暴露 2 个动作工具：`read_file`、`word_count`（模型/记忆后端插件不暴露——它们不是"工具"）。

### 2.2 外部客户端实测（不 import pai_agent）

`scripts/external_mcp_client.py` 是独立脚本，纯手工 JSON-RPC，用来证明"外部"能连：

```bash
python scripts/external_mcp_client.py
```

实测输出：

```
initialize: {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "pag", "version": "2.0"}}
tools/list: ['read_file', 'word_count']
tools/call: {"content": [{"type": "text", "text": "{\"chars\": 349, \"lines\": 21, \"words\": 200}"}]}
```

发布副本同样可连：

```bash
python scripts/external_mcp_client.py "..\..\_publish\agent"
# → tools/list: ['read_file', 'word_count']；word_count 349/21/200
```

### 2.3 外部客户端配置

```json
{
  "mcpServers": {
    "pag": {
      "command": "python",
      "args": ["-m", "pai_agent.mcp_server_pag"],
      "cwd": "<你的仓库路径>/projects/pai-agent"
    }
  }
}
```

## 3. 实现约束

| 约束 | 说明 |
|---|---|
| 方法 | 只实现 `initialize` / `tools/list` / `tools/call` / `notifications/initialized` |
| stdout | 只许 JSON；一行一条；⛔ 任何 `print` 都会污染协议流 |
| 错误码 | 未知方法 `-32601`；参数错误/工具未暴露 `-32602` |
| 工具失败 | 不抛异常，返回 `{"content": [...], "isError": true}` |
| 依赖 | 零第三方，标准库手写（不用官方 MCP SDK） |

## 4. 未做

- SSE 传输（只做了 stdio）
- 资源（resources）/ 提示（prompts）能力
- 认证（本地 stdio 无认证需求）

## 5. 修复记录（P2 复核 A-1）

| 问题 | 修法 |
|---|---|
| A1 命令是占位符 `<启动 server 的命令>` | 换成实际命令 `python ..\..\mcp_server.py` |
| A2 写"同一个 client 连它自己"，不算外部 client | 新增 `scripts/external_mcp_client.py`（不 import pai_agent），并贴实测输出 |
| 审计对象与调用对象不一致 | 两个方向各留一条记录，明确标注哪个方向 |
