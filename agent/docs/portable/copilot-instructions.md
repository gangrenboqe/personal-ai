# Copilot Instructions（从 pai-agent 导出）

## 规则
- P1 对每个「未核到」字段再调一次 search_docs，仍无结果才交付。

## 工具使用
本项目通过 MCP 暴露工具（`read_file` / `word_count`），配置见 `mcp.json`。完整工具清单：`get_time` / `http_get` / `list_dir` / `search_docs` / `write_file`。

## 禁止
- 不要在没有证据时下结论；读不到就写「未核到」。
- 不要省略出处。
