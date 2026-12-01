# MIGRATION.md · 迁移实验记录

> 实验时间：2026-12-01 12:5x
> 目标：把 PAG 的「规则 + 冷记忆 + 一个产物」从一个库迁到另一个环境，记录可验证的数字。
> ⛔ 不做：把「换个模型名再跑一次」当迁移——这里迁的是数据与规则，不是模型参数。

## 0. 先说清这次迁移的边界（不许含糊）

**这次是「同 schema 跨库迁移」——`data/pai_agent.db` → 一个全新空库，两边表结构一样。**
⛔ **不是跨平台迁移**，也不是跨模型协议迁移。跨平台还差什么，见第 6 节。

为什么先做这个：同 schema 跨库是所有跨平台迁移的前提——数据都带不走，换平台无从谈起。
这一步能过，才谈得上往别的 schema 映射。

## 1. 起点与终点

| 项 | 起点 | 终点 |
|---|---|---|
| 库 | `data/pai_agent.db`（P1 主库） | `data/verify_target.db`（全新空库） |
| schema 版本 | 2 | 2（导入时自动建表） |
| 迁移方式 | 导出 JSON bundle → 导入新库 | — |

## 2. 命令

```bash
# 导出
python -m pai_agent --migrate-export out/migration_bundle.json

# 导入到一个全新空库
python -m pai_agent --migrate-import out/migration_bundle.json --db data/verify_target.db
```

## 3. 实测结果（2026-12-01 13:0x，修复后）

```
导出 counts: {'rules': 1, 'cold_memories': 15, 'artifacts': 1}
导出 elapsed_s: 0.009

导入 imported: {'rules': 1, 'cold_memories': 15, 'artifacts': 1}
导入 source:   {'rules': 1, 'cold_memories': 15, 'artifacts': 1}
导入 match:    {'rules': True, 'cold_memories': True, 'artifacts': True}
导入 elapsed_s: 0.187
errors: 无
```

**目标库真实行数（不是只信计数器）**：

```
rules 1 | cold_memories 15 | artifacts 1
```

## 4. 耗时与改动行数

| 指标 | 数值 | 说明 |
|---|---|---|
| 导出耗时 | **0.009 s** | 首版遍历 task 1~9999 查产物，实测 **111.273 s**；改为直查 `artifacts` 表后降到 0.009 s |
| 导入耗时 | **0.187 s** | 全新建库 + 插入（含 artifacts 元数据） |
| 新增代码 | `pai_agent/migrate.py` **180 行** | 纯标准库（含占位任务处理） |
| 改动核心 | **0 行** | `loop.py` / `planner.py` 未动 |
| 新增 CLI | 2 个开关 | `--migrate-export` / `--migrate-import` |

🔴 首版 111 秒是真实缺陷，已修；修前修后两个数字都留着，不藏。

## 5. 丢失项（逐项列出，⛔ 不写「无损失」）

| 项 | 状态 | 说明 |
|---|---|---|
| `rules` | ✅ 迁 | 启用态规则，条数一致 |
| `cold_memories` | ✅ 迁 | 条数一致 |
| `artifacts` 元数据 | ✅ 迁（修复后） | 首版只复制文件、未写表，目标库 artifacts=0 却报 1（复核 C-1 抓出）；已补 INSERT |
| `artifacts.task_id` 关联 | ✅ 处理（二次修复） | 目标库没有源 task 时建**占位任务**（`kind=migrated`，goal 写明"迁移占位：源库 task N 的产物"），避免 task_id 悬空、`--show` 查不到（复核残留小项）。实测：源 task 20 → 目标 task 1 占位，`--show 1` 可查 |
| `steps` | ❌ 不迁 | 本地审计链，目标环境无对应语义 |
| `intents` | ❌ 不迁 | why / alternatives，同上 |
| `learnings` | ❌ 不迁 | 失败与建议规则，同上 |
| `tasks` 元数据 | ❌ 不迁 | goal / status / rubric_json |
| `documents` / `chunks` / `chunks_fts` | ❌ 不迁 | 全文索引，可重建但未迁 |

**一句话**：迁过去的是「能带走的东西」（规则、记忆、产物文件+元数据）；留下的是「本地的过程记录」（审计链、索引）。这不是缺陷，是边界——但必须写清楚。

## 6. 跨平台还差什么（如实说）

要做真正的跨平台迁移（比如迁到另一个 Agent 平台），还缺：

1. **目标平台的写入适配器**：把 bundle 映射成对方的规则/记忆格式——目前没有目标平台，这一步无法实测。
2. **协议层迁移**：把 PAG 的 `native/json/text` 三协议迁到对方的调用协议——这是代码级迁移，不是数据迁移。
3. **审计链重建**：`steps`/`intents` 在对方平台没有对应表，只能转成日志或丢弃。

⛔ 所以本文件**不声称"跨平台迁移已验证"**。只声称：**同 schema 跨库迁移已验证，数据不丢；跨平台还差上面三步。**

## 7. 迁移后的可用性验证（同类型任务，不只是查条数）

```bash
python -m pai_agent --demo --db data/verify_target.db
```

实测输出：

```
artifact: workspace\outputs\1\jd_compare.md sha256=656c57a0bea2ba5119df6f6ea25ae60d155556bc5be912942e622aef0523a7f6 bytes=1972

== 自检故意失败演示 ==
自检未过：失败行 [3]，拒绝交付。
- 第 3 行：缺出处
恢复：上面的正式产物仍是完整表格，未删除出处。
```

**这说明**：迁移后的库能跑同类型任务（jd_compare）、产物落盘、自检五条判据正常、故意失败演示也能抓住——不是只查了个 `select count(*)`。

## 8. 结论

- **可迁**：规则、冷记忆、产物文件 + 元数据——条数与真实行数一致。
- **不可迁**：审计链、索引——已逐项列明。
- **核心零改动**：迁移是外挂模块，不改 `loop.py` / `planner.py`。
- **边界**：同 schema 跨库已验证；跨平台未验证，差哪三步已写在第六节。
