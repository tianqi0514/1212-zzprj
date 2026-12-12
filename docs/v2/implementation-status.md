# 工作台 2.0 实施记录

分支 `1212-codex`，任务书基线 `9a08b8b`。实际检出版本用 `git rev-parse HEAD` 确认。仅在隔离样本中验证，未接触生产数据。

## 交接入口

[安装、建号及恢复](runbook.md) · [咨询师走查](consultant-guide.md) · [验收边界](07-acceptance.md) · [性能记录](performance.md)

## DSH 服务器交付 · 2026-12-12

- 当前使用[服务器入口](server.md)。已将插件、工作台和专用运行环境安装到旧插件及业务服务的同级目录。采用独立空库、现有 DSH 身份、宿主同源路径和专用 Unix 套接字。2.0 后端已启用 systemd 自启，本机试用服务已关闭。保留旧版和变更前的完整 web profile。
- 实际 DSH 0.2.3-alpha.4 中保留 0.5.0 旧插件和 0.2.1 登录插件，新增 2.0.0。Chrome 实测新旧入口相邻，登录后直接打开独立项目列表，学校与产业园可选，未向真实项目库提交测试项目。旧版资产归档可打开。未登录的项目接口返回 401。
- 本次增量实测前端 32 项、宿主与代理 9 项、Python 套接字与原 HTTP 9 项。另跑模拟宿主浏览器测试和真实代理至 Unix 服务临时库的 Chrome 建项、上传、保存、出件、换人。Linux 服务器用独立临时用户与独立库执行 `scripts/dsh-v2/verify.py`，36 → 48、审批拦截、Word 下载及 LibreOffice 24.2.7.2 的 15 页 PDF 通过。真实外部模型、WeKnora、客户样本及专家签字范围未变。
- 下方本机交付和实施记录为此前的隔离测试基线。后续登录与回退应优先按服务器说明执行。

## 本机交付验收

- **应用基线 `11a387a`。** 从 Git 导出的干净源码按安装指南新建 Python 3.11 虚拟环境、构建前端、两次装载、启停并恢复。对账 3 个项目、7 份原件，恢复库独立启动成功。服务默认仅在本机 4182 端口开放。保留原目录和环境变量，执行 `bash scripts/workbench-v2.sh status`，未运行时执行 `bash scripts/workbench-v2.sh start`。用 `demo-writer` 登录查看学校与产业园。停止用 `bash scripts/workbench-v2.sh stop`。
- **回归。** 按[验收与证据](runbook.md#验收与证据)执行 `FEASI_CHECK_PDF=1 bash scripts/check-v2.sh`。基础 Python 38 项、工作台 171 项、前端逻辑 28 项、Chrome 37 项、插件 4 项与模拟宿主加载通过。试点 29/29、全书 3/3、AT-C1–C6 6/6，各组失败、阻塞、未执行均为零。V1–V7 各有一条独立反例命中预期问题。80 轮性能数据来自 `5bf72a4`，前端构建摘要一致，之后只调整了脚注、相应测试和文档。
- **交付。** 两次浏览器下载均已对照制品摘要。审阅稿原有 4 条内部提示，另加 4 条合成意见。仅新意见入库，3 条定位、1 条转人工，二次导入零新增。处理 1 条后从稿件 v2 到 v3，底账不变。用 LibreOfficeDev 与 Poppler 检查 8 份文件，批注前后均为 15 页，第 5 页新增扩班说明，脚注无双号。另用隔离账号复验审批和撤销。运行产物仅保存在仓库外，验收包含报告、4 份可重新上传的合成练习材料、25 张截图、11 份 DOCX、8 份 PDF 和摘要。
- **适用范围。** 本机按稿件版本仲裁并发，选段改写为单段同格式的本地措辞建议。每个行业包提供一份已安装大纲。教育和最小园区样包只用于验证工作流程。提资、人工编写、确定性试算和审阅稿可以在模型关闭时使用。
- **待外部复验。** 在另行授权的环境按[网关说明](../../services/feasi-engine/v2_workspace/jobs.md)校准真实模型、分词器、盲审效果及费用。AT-C1、C3、C4 涉及的模型测试均为隔离回放。按[知识复验](knowledge-evaluation.md)准备 120 题与 30 道反例、向量和 WeKnora，当前为 `pending`。客户规范及定额、脱敏旧库、客户模板、Word/WPS 客户端分页与真实批注、实际 DSH 宿主及专业人员签署未验收。没有向生产写入或对真实项目出件。

## 工单与代码

下面按工单列本机服务的入口。浏览器代码及测试位于 `plugins/dsh-plugin-feasi-workbench/`。服务代码和同名测试位于 `services/feasi-engine/v2_workspace/`。使用仓库根目录的 `bash scripts/check-v2.sh` 重跑统一验证。单项服务测试进入 `services/feasi-engine` 后执行 `python3.11 -B -m unittest v2_workspace.test_模块名`，浏览器测试在前端构建后执行 `npx --no-install playwright test tests/文件名.spec.ts`。

| 工单 | 主要实现 | 验证入口与范围 |
|---|---|---|
| T01 | `acceptance*.py`、离线 `review`、`domain`、`waves` | `test_acceptance`、`acceptance.spec.ts` 与离线回归。旧项目为隔离副本 |
| T02 | `storage.py`、`httpd.py`、`Projects.tsx` | `test_http`、`service.spec.ts`，身份、隔离、切换、撤权 |
| T03 | `v2_schema/001.sql`、`002.sql` 至 `004.sql`、`legacy*.py` | `test_storage`、`test_legacy`，[合成迁移与回退](legacy-migration.md) |
| T04 | `intake*.py`、`assets.py`、`manual_evidence.py`、`quota.py`、`curation.py` | `test_quota`、`test_intake_fields`、`manual-evidence.spec.ts`，合成表与原件定位 |
| T05 | `industry/`、`packs.py`、`ledgers.py`、`LiveMatrix.tsx` | `test_packs`、`test_documents`，未知值、冲突、公式、双份快照和段落影响 |
| T06 | `documents.py`、`edits.py`、`LiveEditor.tsx`、`live-draft.ts` | `test_edits`、`rich.spec.ts`、`passage.spec.ts`，分节保存、逐句处理、同稿冲突和单处补写 |
| T07 | `jobs.py`、`jobs_model.py`、`v2_harness`、`validation*.py` | `test_jobs`、`test_validation`、`test_model_check`，真实任务与隔离应答。[真实模型待授权](../../services/feasi-engine/v2_workspace/jobs.md) |
| T08 | `ooxml*.py`、`render.py`、`LiveDelivery.tsx` | `test_ooxml`、`test_ooxml_rich`、`test_templates`，文件和[版式](templates.md) |
| T09 | `release.py`、`artifacts.py`、`v2_publish/gate.py` | `test_release`、`approval.spec.ts`、`service.spec.ts`，隔离全书、编译中撤权、下载时复核、批注回收 |
| K01 | `library.py`、`weknora.py`、`knowledge_batch.py` | `test_library`、`test_weknora`、`test_knowledge_batch`，[真实三路评测待提供授权样本](knowledge-evaluation.md) |

## 阶段记录

<details>
<summary>展开实施历史。早期缺项以其后修复与上方本机交付验收为准。</summary>

## 首轮

- `bash scripts/check-v2.sh` 基线通过。Python 3.11.15，SQLite 3.53.1，Node 24.13.0，Chrome。38 项 Python、13 项前端逻辑、16 条浏览器流程、4 项插件测试及模拟嵌入。32 项业务验收须另计。
- 已在旧实现复现仅引文漏报、换版补录无法处理、手写意见缺少原句定位。见插件 `tests/review.test.mjs`、`tests/manual.spec.ts` 和补录回归。
- 已修复三项。共用 reviewIssues、补录原位复核、段落身份、手写值逐句定位与采纳或保留。基线脚本复验通过 38 项 Python、28 项前端逻辑、20 条 Chrome、4 项插件及模拟宿主。仅验证离线工作台。下一步接入空项目、身份、真实材料与持久化。

## 运行与恢复

先核对 `git status -sb`、`git log -1 --oneline` 与本记录末尾。按[本机步骤](runbook.md)使用同一份数据目录和虚拟环境。若 4173 已占用，先识别用途，不要结束其他服务。

## T01–T05　项目存储与取证内核

- 上批三项交互修复已推送到 `a53baf2`。新增 `services/feasi-engine/v2_workspace`，在隔离目录复用 001，增量加载 002。会话、角色、命令幂等、版本冲突、原件哈希校验、候选与同名版本纳入 SQLite。支持 TXT、DOCX、XLSX、PDF 和图片，扫描件取决于本机 OCR，不能识别时留给人工。两份独立行业包用十进制计算和依赖图。
- 在服务目录执行 `python3.11 -B -m unittest v2_workspace.test_storage v2_workspace.test_intake v2_workspace.test_assets v2_workspace.test_packs`。首轮连同随后接入的稿件模块共 50 项通过。下一步在 HTTP 和浏览器核验隔离、试算、冻结与稿件恢复。尚未验证真实客户材料、旧项目迁移和发布。

## T01–T06　真实 HTTP 及冻结稿件

- 原件内核已推送到 `420ea4e`。在服务目录运行 `python3.11 -B -m unittest discover -s v2_workspace -t .`，53 项通过。已加入统一脚本。新增 3 条真实回环 HTTP 测试和 6 条稿件测试，覆盖双账号、双项目、角色限制、撤权、冲突、撤回试算、重放、锁、假设、服务重启、选区、证据和人工保护。
- 合成材料先取 36 班再取 48 班。学位 1800 → 2400，生均面积 15.56 → 11.67，地上建安费维持 15400 万元。单价改至 5600 后为 15680 万元。尚未验证浏览器操作。
- 服务命令为 `cd services/feasi-engine && python3.11 -B -m v2_workspace --data "$HOME/.feasi-v2" --port 4182`，仅监听回环地址，Ctrl+C 停止。首次建号仅限受信任的本机。后续账号用同一目录和 `--add-user 名称` 交互创建。下一步接入前端正式服务入口。

## T06–T08　审校与 Word 内核

- 合成项目 HTTP 服务已推送到 `5bfdd82`。新增 `v2_workspace/validation*.py` 和 `ooxml*.py`。在服务目录执行 `python3.11 -B -m unittest v2_workspace.test_validation v2_workspace.test_ooxml`，24 项通过。覆盖 V1–V7 的独立校验、标题或仅引文、证据换版、受保护数值、Word 结构、同一书签漂移、正文修订与批注回读。
- 在合成 DOCX 上验证正文、单元格、跨段和删除锚点，3 条命中、1 条人工。尚需通过服务验证重复导入和审批撤回，未在真实 Word 客户端核版。

## T01–T07　在线共编与标准检索

- 上批 Word 与校验内核已推送到 `c4c7712`。本批新增 `src/LiveWorkspace.tsx` 等正式服务组件，服务直接提供构建后的单页。先在插件目录运行 `npm run build`，再按上文启动服务，浏览器访问 `http://127.0.0.1:4182`。4173 仅供原型预览。
- 插件目录 `npx --no-install playwright test tests/service.spec.ts` 实测 4 条 Chrome 流程通过。覆盖建项、上传绑定、试算发布、断网恢复、重启、选区原件、换项目、两个窗口并发、标准原文及同号条文说明、五档宽度。服务目录 `python3.11 -B -m unittest v2_workspace.test_http v2_workspace.test_library v2_workspace.test_documents` 15 项通过。
- 界面去重后已修正两个定位隐藏内容的浏览器断言。全量脚本曾因并行开发中的队列及旧档迁移模块尚不完整而失败，需再次全跑。下一项接通后台任务和同版审校、审批、下载及批注。

## T06–T07　富媒体与任务队列

- 前端在线版已推送到 `1c18afa`。服务端文稿、OOXML 和校验覆盖表格、列表、归档图片、脚注、留白与交叉引用。003 迁移和 `jobs*.py` 实现持久队列、分节重算、依赖阻断、事件续读、取消、候选与用量。网关需单独授权，配置见 `services/feasi-engine/v2_workspace/jobs.md`。
- 服务目录 `python3.11 -B -m unittest v2_workspace.test_{documents,validation,ooxml,ooxml_rich,jobs,release,http}` 连同下批发布服务共 59 项通过。模型成功返回、升级及异常采用隔离测试替身，未调用付费网关。

## T08–T09　审批、制品及批注服务

- 队列与多媒体内核已推送到 `41f04a8`。004 迁移追加不可变 Word 文件、映射与批注记录。复用 001 的审核与制品门禁，区分编写、专业复核、批准及撤销。用户只有在当前项目、同版稿件和有效决策下才能下载，编译不占写事务。
- `python3.11 -B -m unittest v2_workspace.test_release v2_workspace.test_http` 包含 W01–W04 和真实 HTTP 队列、下载与批注。故意留空两节时下游阻断，人工补正文后可重跑。重复导入不新增任务，编译中撤销批准不登记文件。仅合成账户与测试文稿，未作真实签署。下一步接入可操作的审校和交付界面、进一步核验验收矩阵。

## T03　旧项目迁移演练

- 发布服务已推送到 `21344e4`。新增 [隔离迁移说明](legacy-migration.md)。服务目录 `python3.11 -B -m unittest v2_workspace.test_legacy` 和 `python3.11 -B -m v2_workspace.legacy` 通过。无新写入时验证回切，有新写入时保持暂停并独立恢复。新旧入口未同时开放，迟到命令受阻。演练只使用合成副本。

## T05–T09　试算、编写与交付操作

- 旧项目演练已推送到 `1f4e019`。正式界面已接入多媒体、助手只读试算、正文变更、审校、后台队列、专业复核、审批、导出及批注。试算后实际浏览器下载审阅稿并检查 2400 学位、11.67 生均、15400 万元，回传批注二次导入无重复。
- 运行 `npm run build` 后 `npx --no-install playwright test tests/rich.spec.ts tests/service.spec.ts tests/acceptance.spec.ts` 可复核。初次全跑 28/30，D03/D04 发现滚动回调错误导致白屏，修复后浏览器验收分组已复验。Rich 支持平级列表、交叉引用、表格行列和单元格、脚注、留白和 PNG/JPEG/WebP 归档图。全量脚本待最终复跑。
- 性能优化采用 SQLite WAL，冻结稿件摘要按实例复用，已验证的文档对象仅在同事务未变更期间复用。1000 块工作区读取两次探索测量从约 330 ms 降至约 95 ms，不等同于正式 p95。含试算、发布和审校的 75 项服务回归通过。

## T04–T09　定额、逐句建议、恢复与 PDF

- 上批在线贯通已推送到 `00b4f21`。本批新增授权 XLSX 定额按地域和档位精确取值，试算与确认核对原件。核定、撤权、换版复算、受保护原句定位与还原为新稿均设独立测试。采纳前逐项核对，同段存在旧绑定时须另行同意更新。恢复旧稿不回退已确认底账。
- LibreOffice 实测发现只检查 XML 未发现的 OPC 命名空间兼容问题，已修复。生成 PDF 使用当前用户可用的 LibreOffice 和 Poppler，macOS 私有配置指定系统中文字体，缺中文字时阻止展示。实际打开审阅稿、隔离正式稿、提资单和简报，抽查封面、目录、中文、章节、页码、表格和水印。仅实测 LibreOfficeDev 26.8 开发版，Microsoft Word 未实测。
- 运行 `FEASI_CHECK_PDF=1 npx --no-install playwright test tests/service.spec.ts` 可覆盖预览。浏览器分别跑过 48 班试算和 Word 往返、同段核对及撤销恢复，服务目录 `python3.11 -B -m unittest v2_workspace.test_quota v2_workspace.test_edits` 覆盖定额和意见。

## T01–T09　安装、全量验收和性能基线

- 上一批已推送至 `57d9722`。新增[安装恢复指南](runbook.md)、五身份三项目样本、完整回归适配器与[实测性能](performance.md)。`bash scripts/check-v2.sh` 末尾逐字段比对试点 29 项、全书 3 项和 AT-C1–C6。`FEASI_CHECK_OUTPUT` 指向仓库外、权限为 0700 的空目录。
- 独立运行验收适配器得到 29/29、3/3、6/6，覆盖真实 SQLite、真实 Chrome、模拟网关和合成样本。AT-C1、C3、C4 不代表已接通获准的实际模型和计数器。四角色审批撤销、80 轮 p95 与独立副本安装已分别执行。待人工摘录和知识审核合入后，用干净源码复跑。

## T02–T06　原页摘录、核定资料与换版防护

- 上批安装与验收工具已推送至 `e394406`。扫描件支持框选页图，文本可按字符范围摘录。原版不改，新增候选需再裁定。专业复核人员可按适用对象核定强条和主范本，撤回后必须更新底账。项目默认本地搜索，可选 WeKnora 以授权清单约束。
- 重建试算影响索引时纳入当前稿件的实际章节、表格、行、单元格与人工保护。确认记录内独立冻结事实与章节分工，撤销后重签不能复活旧任务。服务目录 `python3.11 -B -m unittest discover -s v2_workspace -t .` 157 项通过，之后摘录边界另跑 6 项。浏览器单独跑通人工摘录两条和标准核定撤回。K01 真实对照仍无授权语料。

## T08–T09　建项版式和 Word 模板

- 上一批原件核定与双份确认已推送到 `ddd8586`。默认 A4 保留，两种新版式已用真实建项和 PDF 转换验证，详见[模板说明](templates.md)。同一审阅稿经典版 15 页、紧凑版 14 页，均为 LibreOffice 实测。客户模板、印章与 Word/WPS 分页待授权样本及客户端。

## T04–T07、K01　正文补写与标准引用

- 版式已推送至 `1fbfba0`。从技术标准插入原文与出处前复查授权及原件，服务在保存和签发前拒绝已撤权的条文。支持从已有原件补写单个留白，或绑定已定的指标。选段改写提供本地措辞建议，限同段同格式正文，须点选替换。助手识别 36 → 48 的明确指令，遇到多栋和学段歧义先提示选取。
- 构建后在插件目录执行 `npx --no-install playwright test tests/passage.spec.ts`，3 项通过。初测发现新标准上传后还停在旧资料，已修复并复验。服务目录运行 `python3.11 -B -m unittest v2_workspace.test_library v2_workspace.test_http v2_workspace.test_weknora v2_workspace.test_knowledge_batch`，25 项通过。合成目录禁止真实模型与外部检索。[K01 对照方法](knowledge-evaluation.md)用真实授权题集与向量时方可出分。

## T01–T09　干净安装与下一版交付

- `613e577` 导出纯净源码，使用独立 venv 安装。两次装载均保留账号，已停服并恢复对账 3 个项目、7 份文件。执行 `FEASI_CHECK_PDF=1 bash scripts/check-v2.sh`，38 项基础 Python、164 项工作台 Python、28 项前端逻辑、37 项 Chrome、4 项嵌入与模拟 DSH 宿主通过。逐字段验收 29+3 项、AT-C1–C6 全通过，范围为合成数据及隔离适配器。
- 追加浏览器复验。导入合成批注 4 条，再导入重复 4 条，编写人单独补写后将一条关联新稿段落，导出第二份 Word 并重载，核对批注决定、相同底账、新版本摘要和正文。开启 `FEASI_ROUNDTRIP` 指向仓库外全新目录可保留证据。五档宽度与扩展后的浏览器用例均通过。
- 行业列表、适用大纲、定额表头别名及试点章节改由服务端已装包提供。服务目录 `python3.11 -B -m v2_workspace.model_check` 使用离线应答通过，未读取令牌、未向外发送材料。WPS 仅能定位应用进程，未取得文档窗口，不能据此确认排版。待合入提取配置后锁定最终代码复验。

## T04、T07　行业边界与性能复测入口

- 上批应用已推送到 `2c70e4b`。提取字段、单位、倍率和别名放在 `industry/intake/`。启动时加载，学校与产业园分别校验，原冻结包内容未改。新增临时仓储包，仅验证识别、换算、冲突和隔离。49 项资料与行业组合回归通过。
- 引用位置明细新增了第二个展开控件，旧性能脚本因定位不唯一而停止。已改用影响范围定位并断言 15 处实际引用，快速冷热各一轮通过。将从本次提交独立导出，重跑全量回归和 80 轮测试。

## T04　修复干净安装中定额原件复核失败

- 在 `fa29cef` 干净源码上执行统一回归，基础 38 项通过，工作台 170 项中 6 项定额复验失败。当时已停止后续验收。原因是标准归档跳过了表头识别，核定重读却识别了表头。同一文件产生了不同定位记录。
- 已将表头识别与候选产出分开。标准和范本始终保留表头，禁止抽取为项目事实。保留核定时对原件的完整校验，新增相同 XLSX 双路径锚点相等、标准零候选的反例。在服务目录运行 `python3.11 -B -m unittest v2_workspace.test_quota v2_workspace.test_intake v2_workspace.test_intake_fields v2_workspace.test_manual_evidence v2_workspace.test_library v2_workspace.test_curation v2_workspace.test_assets`，48 项通过。下一步重新安装再整体验证。

## T08　改用原生脚注标号

- `5bf72a4` 再次从纯净源码安装，基础与工作台 Python 分别通过 38、171 项，前端逻辑 28 项、Chrome 37 项、插件 4 项及模拟宿主通过。业务试点 29/29、全书 3/3、AT-C 6/6，七类校验均留存实际问题记录。合成批注往返后稿件由 v2 变为 v3，已处理意见指向新段落。
- 核对批注前后第 5 页发现 LibreOfficeDev 会把自定义出处编号和行内文字各显示一遍。改用原生脚注编号，由客户端统一排号，仍按原件、版本与位置披露出处。服务目录 `python3.11 -B -m unittest v2_workspace.test_ooxml v2_workspace.test_ooxml_rich v2_workspace.test_release v2_workspace.test_quota v2_workspace.test_templates` 30 项通过。将用相同主路径重编译核版。

</details>
