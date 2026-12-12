# 工作台 2.0 实施记录

分支 `1212-codex`，任务书基线 `9a08b8b`。实际检出版本用 `git rev-parse HEAD` 确认。仅在隔离样本中验证，未接触生产数据。

## 首轮

- `bash scripts/check-v2.sh` 基线通过。Python 3.11.15，SQLite 3.53.1，Node 24.13.0，Chrome。38 项 Python、13 项前端逻辑、16 条浏览器流程、4 项插件测试及模拟嵌入。32 项业务验收须另计。
- 已在旧实现复现仅引文漏报、换版补录无法处理、手写意见缺少原句定位。见插件 `tests/review.test.mjs`、`tests/manual.spec.ts` 和补录回归。
- 已修复三项。共用 reviewIssues、补录原位复核、段落身份、手写值逐句定位与采纳或保留。基线脚本复验通过 38 项 Python、28 项前端逻辑、20 条 Chrome、4 项插件及模拟宿主。仅验证离线工作台。下一步接入空项目、身份、真实材料与持久化。

## 运行与恢复

先检查 `git status -sb`、`git log -1 --oneline`，对照任务书和现有结果。插件目录缺依赖时运行 `npm ci --ignore-scripts`。原型在插件目录运行 `npm run build && npm run preview`，默认端口 4173。完整服务启动路径随开发补充。

## T01–T05　项目存储与取证内核

- 上批三项交互修复已推送到 `a53baf2`。新增 `services/feasi-engine/v2_workspace`，在隔离目录复用 001，增量加载 002。会话、角色、命令幂等、版本冲突、原件哈希校验、候选与同名版本纳入 SQLite。支持 TXT、DOCX、XLSX、PDF 和图片，扫描件取决于本机 OCR，不能识别时留给人工。两份独立行业包用十进制计算和依赖图。
- 在服务目录执行 `python3.11 -B -m unittest v2_workspace.test_storage v2_workspace.test_intake v2_workspace.test_assets v2_workspace.test_packs`。首轮连同随后接入的稿件模块共 50 项通过。下一步在 HTTP 和浏览器核验隔离、试算、冻结与稿件恢复。尚未验证真实客户材料、旧项目迁移和发布。
