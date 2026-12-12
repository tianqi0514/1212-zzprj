# 工作台 2.0 本机安装与恢复

内网已部署版本请使用 [DSH 服务器操作说明](server.md)。本页仅供独立开发与合成回归。

完整服务由本地 Python 进程提供网页、项目 API 和持久任务队列，监听本机回环地址。默认地址为 [http://127.0.0.1:4182](http://127.0.0.1:4182)。已有 DSH 入口和 Vite 的 4173 页面用于离线预览。在完整服务中，底账、稿件、授权和出件记录写入独立 SQLite 工作库。

## 第一次运行

在仓库根目录使用 Bash。需 Python 3.11（含 venv、SQLite JSON）、Node 22.19 或更新版本、npm。2026-12-12 在 macOS 的独立源码副本实测 Python 3.11.15、SQLite 3.53.1、Node 24.13.0，完成新环境安装、连续两次装载、启动、重启和恢复。Linux 仍需单独验证。

```bash
export FEASI_V2_DATA="$(mktemp -d)"
SYNTHETIC_DATA="$FEASI_V2_DATA"
export FEASI_V2_ENV="$(mktemp -d)/python311"
export FEASI_V2_PORT=0
bash scripts/workbench-v2.sh install
bash scripts/workbench-v2.sh doctor
bash scripts/workbench-v2.sh seed
bash scripts/workbench-v2.sh start
bash scripts/workbench-v2.sh status
```

打开终端打印的地址。端口 0 表示自动分配，重启后以 `status` 为准。以上路径用于临时验收，重开终端需使用原有目录。持久使用时，参考[无秘密配置示例](../../scripts/workbench-v2.env.example)，在仓库外指定稳定路径并在当前 Bash 会话显式加载。脚本不会自动读取其他服务的配置。

首次安装在独立 venv 安装 Pillow 12.3.0，从插件锁文件执行 `npm ci --ignore-scripts` 再构建。需可用的受信软件源或缓存。发现已装依赖会先验证，避免清空原目录。升级锁文件时在新检出目录重装。PDF 文本和扫描页需 Poppler 的 `pdfinfo`、`pdftotext`、`pdftoppm`。OCR 在 macOS 优先使用 Swift 和 Vision，其他环境需 Tesseract 及简体中文、英文语言包。缺少 `pdfinfo` 时无法接收 PDF，请先安装 Poppler。已归档、能打开原页的材料若仅缺 OCR，可按界面提示人工摘录。完整回归另需 Chrome 和 OpenSSL 3。

### 试用三组样本

`seed` 只向空的私有目录装载。五个测试账号各有独立随机口令，首次生成在数据目录中的 `synthetic-logins.txt`，仅当前系统用户可读写。请在本机私下查看，勿粘贴到聊天、日志或工单。重复装载会保留已编辑项目和账号。初始化中断或需要原始状态时另选空目录。

| 登录名 | 可试操作 |
|---|---|
| `demo-writer` | 当前项目所有者，核对事实、管理成员、编辑报告 |
| `demo-editor` | 共编、试算和核对修改建议 |
| `demo-review` | 专业复核流程 |
| `demo-approve` | 业务批准流程，仍受稿件条件约束 |
| `demo-reader` | 只读查阅 |

用不同浏览器配置文件分开各账号，同一浏览器的不同端口也可能共享登录 Cookie。样本均未签署复核或批准。

1. **青禾实验中学**已有 v1 底账。36 班、每班 50 人，学位 1,800 个，生均地上面积 15.56 ㎡。从正文试算 48 班，应看到 2,400 个学位、11.67 ㎡。先取消再确认，刷新复核新版本。单价为假设，地上建安费试算仍为 15,400 万元。试点前在界面核对并确认本版，再依次检查第 3 章、5.2.2、5.2.3、第 7 章及第 9 章。
2. **东桥中学**保留 36 班任务书和 48 班比选意见，班数待裁定。到项目事实查看两处原文并选取依据。核对其余候选，预览后再发布首版底账。
3. **河湾产业园**采用第二行业包。4 栋厂房，每栋 4,900 ㎡，总面积 19,600 ㎡。出租率和单价为假设。检查切换项目后行业字段、章节和依据均随之变化。

### 从空项目开始

先保留合成目录路径 `SYNTHETIC_DATA`，然后使用单独的空目录，跳过 `seed`。服务首次载入会创建新工作库，按网页提示创建第一位本地用户并登录。先建项目，再上传任务书和规划条件。项目所有者可为其他本地账号分配角色。

```bash
bash scripts/workbench-v2.sh stop
export FEASI_V2_DATA="$(mktemp -d)"
bash scripts/workbench-v2.sh start
# 在网页上完成首个账户注册后，可交互式添加另一位用户
bash scripts/workbench-v2.sh add-user second-editor
```

## 行业资料和版式

随源码分发整个 `services/feasi-engine/v2_workspace/industry/`。顶层 JSON 指定已安装大纲、依赖、字段、规则与计算。`intake/` 指定候选别名、倍率和单位，服务启动时按包校验。`options/guides.json` 提供试点范围、建项字段和定额表头别名。改动后重启。新项目从已安装行业包选择适用大纲，一包对应一份全书大纲。切勿直接修改在用项目已冻结的规则或删减必审章节。版式选择见[模板说明](templates.md)。

## 模型与运行边界

普通 `start` 关闭外部模型。无需凭据即可录入、算量、共编、执行本地检查和编译审阅稿。模型写作与独立复核缺少授权或依据时转人工。合成演练目录同时禁止外部模型和外部补充检索。可选的 WeKnora 补充检索有独立开关和授权清单，详见 [K01 检索复验](knowledge-evaluation.md)。

有书面外发权限和已批准额度后，在另一套获准环境按[模型配置说明](../../services/feasi-engine/v2_workspace/jobs.md)设置项目白名单、网关、模型、匹配的本地分词器与预算。由服务进程的秘密管理工具注入令牌，手工停止后执行 `bash scripts/workbench-v2.sh start --models`。需同时启用 `FEASI_JOBS_ENABLED=1`。状态中的“已选择读取授权模型配置”只说明启动参数，真实模型名、用量与响应需在授权环境核对。撤销授权后应停止外发、核对在途用量，再按普通方式重启。

服务只适用于受控本机环境。不要暴露公网或将测试账号、测试规则用于真实项目。浏览器关闭后服务继续运行。重启可恢复持久任务，已发出且结算状态未知的请求交人工核查，避免重复扣费。

## 验收与证据

先检查测试用 4173 端口是否空闲。统一回归会构建浏览器包，建议使用独立源码副本。以下命令保留报告到仓库外。

```bash
export PYTHON="$FEASI_V2_ENV/bin/python"
export FEASI_CHECK_OUTPUT="$(mktemp -d)"
export FEASI_CHECK_PDF=1
export FEASI_CAPTURE="$(mktemp -d)"
export FEASI_ROUNDTRIP="$(mktemp -d)"
bash scripts/check-v2.sh
```

`FEASI_CAPTURE` 保存五档宽度与四个入口的实测截图。`FEASI_ROUNDTRIP` 保存第一次审阅稿、合成批注回传、处理一条批注后的新稿和版本摘要。每次复跑请指定新的空目录。

统一回归最后会执行 `v2_workspace.acceptance`。导出的干净源码无 Git 元数据时，请在运行脚本前设置 `export FEASI_CHECK_COMMIT=导出时的提交号`。如已构建且仅需重跑验收矩阵，在服务目录执行 `"$PYTHON" -B -m v2_workspace.acceptance --output "$(mktemp -d)"`。单独运行时可追加 `--commit "$FEASI_CHECK_COMMIT"` 明确传入上述提交号，或在 Git 检出目录追加 `--commit "$(git rev-parse HEAD)"`。PDF 实测需安装有中文字体的 LibreOffice、Poppler。移除 `FEASI_CHECK_PDF` 可在没有转换环境时单独验证 Word。

验收读取 [32 项场景](acceptance-cases.json)，分试点 29 项、全书 3 项，另列方案 C 六项。检查 `acceptance.md` 和 `acceptance.json` 中的逐字段比较与制品摘要，核对 `word/` 下的提资单、简报、审阅稿、批注回传与隔离审批样例。另有 `diff.json`、48 班审阅稿和园区审阅稿。失败或阻塞返回非零状态。浏览器用真实本机服务，模型及计数器用隔离替身。文档自动化检查覆盖 OOXML 与批注定位，目标 Office 客户端分页、专家签字、真实模型和客户数据质量另行验收。

## 停服、备份和回退

先保存编辑并核对任务状态。用相同数据目录执行 `bash scripts/workbench-v2.sh stop`。脚本匹配同一用户、进程启动时间和命令摘要，仅停止本脚本启动的服务。未运行时 `status` 返回 3，重复停止不删除数据。端口冲突可改为 0。健康检查失败时检查数据目录的 `.workbench-control/service.log`，勿直接转发原始日志。

以下演练只接受合成目录。若已切至空库示例，先在同一终端停止它，再用首次运行时保存的 `SYNTHETIC_DATA` 指向合成目录。恢复目录须不存在，父目录须已存在。

```bash
bash scripts/workbench-v2.sh stop
export FEASI_V2_DATA="${SYNTHETIC_DATA:?请先指定原合成目录}"
RESTORED="$(mktemp -d)/recovered"
bash scripts/workbench-v2.sh rehearse "$RESTORED"
FEASI_V2_DATA="$RESTORED" FEASI_V2_PORT=0 bash scripts/workbench-v2.sh start
# 登录并核对项目、原件、底账、稿件和已生成的交付文件后停止副本
FEASI_V2_DATA="$RESTORED" bash scripts/workbench-v2.sh stop
```

本机合成恢复核对了三个项目、七份文件。演练在临时目录内加密备份，恢复后逐项核对结构、记录、文件和摘要。临时密钥仅在此次进程中持有。恢复副本沿用原测试身份，明文口令文件留在原目录。演练不会生成可长期保管的备份。

升级前停止旧入口，将数据库、WAL、原件、模板、交付文件及对应程序版本交由获准的加密备份系统保存。确认密钥可恢复。在独立副本安装新版本、核对脚本校验和与有序增量迁移，复查项目数、摘要、原件定位、角色和历史出件后方可切换。出现迁移校验失败时保留现场，禁止直接改 SQL 历史或删库重建。新版没有新增业务写入时，可停新版后用原程序及核验过的旧快照恢复。已有新写入时暂停两端写入、保全两份历史并对账，未完成无损转换前保持只读。旧版切换范围和限制见[旧项目恢复与切换演练](legacy-migration.md)。
