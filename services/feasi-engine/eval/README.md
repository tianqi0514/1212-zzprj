# 知识单元（KU）金标准评测指南

本目录存放「标准规范（P0）」与「历史可研报告（P1）」抽取链路的金标准语料、完整性清单、评测脚本与历次评测报告。

## 目录结构

- `gold/*.jsonl`：直接人工阅读原始 PDF/DOCX 标注并冻结的金标准知识单元（严禁由抽取流水线输出复制生成）。
- `gold/MANIFEST.json`：全部金标准文件的 SHA256 校验清单，`run_eval.py` 启动前自动校验，防篡改。
- `gold/CHANGELOG.md`：金标准冻结及事实遗漏勘误记录（每次变更均写明依据，不以提分为目的修改）。
- `run_eval.py`：一键评测脚本，支持 P0（标准规范）与 P1（历史报告与变量对齐），自动输出 `.md` 与 `.json` 报告。
- `reports/`：历次评测报告（含基线对比、Token 统计、耗时与逐文档明细）。

## 一键运行评测

```bash
cd /data/tianqi-1209-写作/services/feasi-engine

# 1. 运行 P0（标准规范：建标109、核准备案条例、GB50099、GB50352 及 3 份仅封面反例）
python3 eval/run_eval.py \
  --phase p0 \
  --vision-model local_qwen_vl \
  --text-model deepseek_flash \
  --workers 4 \
  --token-budget 500000 \
  --tag p0_check

# 2. 运行 P1（非教育标准 建标144 + 将台乡 10 章新版 + 朝阳实验小学旧 15 章）
python3 eval/run_eval.py \
  --phase p1 \
  --vision-model local_qwen_vl \
  --text-model deepseek_flash \
  --workers 4 \
  --token-budget 450000 \
  --tag p1_check

# 3. 仅测单个文档或切换内网免费模型
python3 eval/run_eval.py \
  --phase p0 \
  --docs jb109_2008 \
  --vision-model local_qwen_vl \
  --text-model local_qwen_vl \
  --workers 4
```

- 语料默认路径：`/data/tianqi-1209-写作/workspace/eval_corpus/`（可通过 `--corpus-dir` 指定本地目录）。
- 并发上限：内网 vLLM 共享资源，建议 `--workers <= 4`。
- 开启逐块耗时与 Token 诊断日志：前置环境变量 `FEASI_KU_DEBUG=1`。

## 门禁标准

| 期别 | 门禁指标 |
| --- | --- |
| P0（标准规范） | `constraint` 召回率 ≥ 85%、准确率 ≥ 90%；`jb109` 定额表单元格准确率 ≥ 95%、表级召回 = 100%；`process_rule` 召回率 ≥ 90%；仅封面反例误出 = 0；未过引句校验进入 `verified` = 0；41 页端到端耗时 ≤ 180s |
| P1（报告与变量） | `project_fact` 召回率 ≥ 85%（核心变量）、准确率 ≥ 90%；将台乡第 3 章公式图从 `households` 连通至班数/规模；非教育标准（建标 144）定额表单元格准确率 ≥ 90%；全局变量对齐率 ≥ 90% |

## 如何增补金标准

1. **直接核对原件**：文本层 PDF 使用 `pdftotext -layout`；扫描页与表格页使用 `pdftoppm -r 150` 渲染为图片人工逐格核读；DOCX 读取原段落与原表。**禁止**将任何模型/流水线输出复制为金标准。
2. **遵循统一 Schema**：每行一条 JSON，必填 `gold_id`、`unit_type`、`doc_kind`、`doc_id`、`title`、`variables`、`condition`、`payload`、`evidence`（含逐字 `quote`、页码、条号或表号）、`ambiguous`（拿不准标 `true`，不计入召回率分母）。
3. **更新校验清单与日志**：
   - 在 `gold/CHANGELOG.md` 追加本次新增或勘误说明；
   - 重新计算所有 `gold/*.jsonl` 的 SHA256 并更新 `gold/MANIFEST.json`；
   - 将新增语料文件同步到 `eval_corpus/`，并在 `run_eval.py` 注册评测配置。
