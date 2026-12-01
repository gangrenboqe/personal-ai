# REVIEW.md · 写/审分离

> 目的：让「写的人不审自己」第一次落进代码，而不是只写在规矩里。
> 实现：`pai_agent/review.py` + `python -m pai_agent --write-review` / `--review <task_id>`

## 1. 隔离怎么做的（三条）

1. **审的人不读写方的自述。** `review.py` 只读三样：产物文件、`rubrics/*.json`、`workspace/inputs/*.md`（原始材料）。
   ⛔ 不读写方写的计划说明、步骤日志、任何「已完成/已通过」的话。
2. **判据不共用。** 审查方按 `rubrics/*.json` 逐条判定；写方用的是生成指令，两套东西分开。
3. **结论必须能复算。** 每条判定带依据；出处由审查方自己按 **chunk 规则** 复算（不是数行号）。

## 2. 命令

### 2.1 一条命令跑完整「写→审」

```bash
cd projects/pai-agent
python -m pai_agent --write-review
```

实测输出（2026-12-01 13:1x）：

```
[writer]   ...\workspace\outputs\24\write.md
[reviewer] ...\workspace\outputs\24\review.json
# 审查结论：通过
行数：6
- [PASS] 公司名与岗位名与原文一致
- [PASS] 薪资有数字或写「未核到」
- [PASS] 学历有原文或写「未核到」
- [PASS] 城市与面试形式有原文或写「未核到」
- [PASS] 每行都有出处（[文件名#片段号]）
- [PASS] 出处可被审查方独立复算
两份产物：write.md + review.json；审查 step=9001
```

两份产物都在 `workspace/outputs/<task_id>/` 下：`write.md` 给写方，`review.json` 给审方。

### 2.2 单独审已有产物

```bash
python -m pai_agent --review <task_id>
python -m pai_agent --review <task_id> --review-product <path>
```

审查结果落两处：`workspace/outputs/<task_id>/review.json` + `steps` 里一条 `review:independent`（seq ≥ 9001，**打印的是实际 seq，不是硬编码**）。

## 3. 三轮对抗实测（2026-12-01）

### 轮 1 · 合格产物 → 通过

```
# 审查结论：通过
行数：6
（六条全 PASS）
```

### 轮 2 · 删掉第 2 行出处 → 不通过

```
# 审查结论：不通过
- [FAIL] 每行都有出处（[文件名#片段号]）
    · 缺出处
- [FAIL] 出处可被审查方独立复算
    · 第 2 行出处缺失或格式不对：'无出处'
```

### 轮 3 · 把出处补回 → 通过

```
# 审查结论：通过
（六条全 PASS）
```

### 轮 4 · 无效片段号 `[jd_aliyun.md#5]` → 不通过（复核 B-1 抓出的缺陷）

```
# 审查结论：不通过
- [FAIL] 每行都有出处（[文件名#片段号]）
    · 出处不存在
- [FAIL] 出处可被审查方独立复算
    · 第 1 行出处指向不存在的位置：jd_aliyun.md#5
```

**这一轮最关键**：`jd_aliyun.md` 有 21 行、但只有 **4 个 chunk**。首版用行号复算，`#5` 落在 21 行范围内就被放过了——这是假 PASS。修法见第 5 节。

## 4. 审查方读到/读不到什么（每次输出都会打印）

```
## 审查输入范围
- 读：产物文件（只读）
- 读：rubrics/jd_compare.json
- 读：workspace/inputs/*.md（原始材料）
- 不读：写方的计划说明
- 不读：写方的步骤日志
- 不读：写方的任何「已完成/已通过」自述
```

## 5. 两处实现缺陷（如实记）

| # | 缺陷 | 修法 | 谁抓出的 |
|---|---|---|---|
| 1 | `parse_markdown_table` 丢 `doc` 字段 → `_check_row` 拿不到原文 → 把合格产物误判「与原文不一致」 | 从出处列 `[文件名#片段号]` 反推 `doc` 与 `cite_index` | 我自己重跑合格产物时暴露 |
| 2 | `valid_citations` 用**行号**，而写方的 `#片段号` 是 **chunk seq** → `[file#5]`（文件 4 段 21 行）被判 PASS | 改用 `memory.chunk_text()` 复算，与写方同一套 chunker | **P2 复核方（B-1）** |

教训：审查方自己也要被审查。第 1 个是自测抓的，第 2 个是别人抓的——**只靠自己测，会漏掉"判据和目标不一致"这类错**。

## 6. 已知边界

- 判据是**结构性的**（字段有没有、出处对不对、片段号存不存在），不是语义审查。「这句话说得对不对」判不了。
- 审查方和写方在同一台机器、同一个仓里，靠的是**输入隔离**，不是进程隔离。
- 对抗样例是手工造的，不是自动生成的对抗集。
