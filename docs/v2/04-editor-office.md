# ADR 04　工作台编辑器、Word 复核与交付

**建议采纳，待接入验证。** 2026-12-12。首批教育类项目先从第 3 章进入，联动 5.2.2、5.2.3 和第 7 章，再核第 9 章的风险提示。用“36 班改 48 班”和“补上楼层资料”验收编辑、重算、审批和审阅稿。试点通过后再做全书正式交付，详见[发布验收](07-acceptance.md)。

## 1　决定

在 DSH 应用插件内用 **Tiptap 3 开源核心、ProseMirror 和 React** 做按节编辑。服务端维护稿件版本、底账、证据、校验、审批和模板。Word 是供总工复核和对外提交的文件格式。首版采用分节并行、块级乐观并发控制和建议卡。出现多人同时编辑一节的实需后加自托管 Yjs 与 Hocuspocus。首版无需 Tiptap 商业扩展或外部文档转换服务。

关键取舍是允许编辑器与 Word 有分页差异，换取每个数字、结论和人工修订都能追溯。涉及页码、跨页表和字体的验收以指定版本的 Word 打开交付文件为准。如果采购条件变成“客户现有复杂 DOCX 必须直接共编且原格式往返”，应重新立项做 Office 集成验证，保留底账和审批接口。

本次已提供独立的 [发布策略](../../services/feasi-engine/v2_publish/gate.py) 和 [离线测试](../../services/feasi-engine/v2_publish/test_gate.py)。下文的编辑器、数据库改造、Word 编译和 Office 适配是研发设计，尚未接入 v0.5。

## 2　候选方案及成本边界

| 路线 | 用户体验、批注与协同 | DOCX 与私有化边界 | 结论 |
|---|---|---|---|
| **Tiptap 3 + ProseMirror** | 用 React NodeView 做可点击的数据、证据与缺项。ProseMirror 事务映射选区。自研业务批注和建议，协同可选开源 Yjs 服务 | MIT 核心自托管。最终由我们把受控结构编成 Word。官方转换、评论、修订各有订阅条件 | 首选，可以把改值、查证据、批改放在同一节内 |
| **Lexical** | React、DecoratorNode、Yjs 均可用。业务评论、变更建议与 ID 映射仍需实现 | MIT 核心可自托管。需同等投入建设 DOCX 编译与回读 | 团队已有 Lexical 插件资产时可替换，保持领域数据结构不变 |
| **Word + Office.js** | 用户在已部署的 Word 里打开文档，任务窗格提供查依据与反馈。按客户端检测批注、书签、内容控件 API。多人共编沿用客户 Office 环境 | 使用目标 Word 客户端复核原生 OOXML。需相应的 Word 使用权和加载项部署条件。内网验证 Web 资源可达性 | 对总工有价值，二期再建设。保持浏览器独立工作能力 |
| **Microsoft 365 网页版 + WOPI** | 工作台是文件宿主，微软网页编辑器提供 Word 操作与协作。保存、文件锁与权限由宿主衔接 | 对接微软云须审查 CSPP 资格、存储部署和编辑用户许可证。客户自管存储的纯内网项目与该计划要求不匹配 | 不作首期依赖。WOPI 是协议，第三方 WOPI 编辑器有各自的条款 |
| **ONLYOFFICE Docs** | 可嵌入文档编辑、评论、修订、多人共编。以文件版本和保存回调接入，另做业务块映射 | 可自托管。社区版 AGPLv3，注意衍生作品、网络分发和品牌要求。闭源集成交付优先向厂商确认 Developer Edition 的商用范围和报价 | 若客户坚持浏览器内直接编辑 Word 文件，优先拿真实复杂版式做兼容性样测 |
| **Collabora Online** | 以 WOPI 对接存储，Writer 支持 DOCX、评论和修订。多人共同操作文件 | 可部署在自有环境，免费 CODE 官方定位开发测试。生产支持及面向客户的嵌入分发按商业合作方案确认 | 适合已有该办公体系的客户，先测跨页表、域、批注和书签回存 |

**依据与限制。** 这是针对本项目的工程选择。各厂商文档说明产品能力，未在本次对比中实测厂商产品的中文排版质量。商用前按锁定的版本、实际分发方式、用户规模和合同复核，尤其不要把试用权当作对外交付授权。

- Tiptap 的 [MIT 仓库](https://github.com/ueberdosis/tiptap)、[3.0 版本说明](https://tiptap.dev/tiptap-editor-v3)、[React NodeView](https://tiptap.dev/docs/editor/extensions/custom-extensions/node-views/react)、[ProseMirror API](https://prosemirror.net/docs/ref/) 和 [开源协同扩展](https://tiptap.dev/docs/editor/extensions/collaboration) 支持上述选型。随分发包保留相应版权与许可证。官方 [Pro 评论](https://tiptap.dev/docs/guides/pro-extensions)、[付费修订](https://tiptap.dev/docs/tracked-changes/getting-started/overview)、[订阅转换](https://tiptap.dev/docs/conversion/getting-started/overview) 及 [DOCX 批注往返限制](https://tiptap.dev/docs/conversion/content-types/structures-and-media/comments) 单独评估。自建开源服务和采购厂商 [企业私有化服务](https://tiptap.dev/knowledge/what-counts-as-a-document) 的成本分别核算。
- Lexical 参见 [MIT 仓库](https://github.com/facebook/lexical)、[节点模型](https://lexical.dev/docs/concepts/nodes) 和 [React 协同](https://lexical.dev/docs/collaboration/react)。
- 微软参见 [Word 加载项](https://learn.microsoft.com/en-us/office/dev/add-ins/word/word-add-ins-programming-overview)、[WordApi 1.4](https://learn.microsoft.com/en-us/javascript/api/requirement-sets/word/word-api-1-4-requirement-set?view=word-js-preview)、[CSPP 资格与许可证](https://learn.microsoft.com/en-us/microsoft-365/cloud-storage-partner-program/online/overview)。
- ONLYOFFICE 参见 [编辑模式示例](https://api.onlyoffice.com/docs/docs-api/get-started/try-docs)、[保存回调](https://api.onlyoffice.com/docs/docs-api/usage-api/callback-handler)、[社区版许可](https://helpcenter.onlyoffice.com/docs/installation/community/faq) 与 [开发者版许可](https://helpcenter.onlyoffice.com/docs/installation/developer/faq)。
- Collabora 参见 [Writer](https://www.collaboraonline.com/fr/writer/)、[SDK 手册](https://sdk.collaboraonline.com/CO-SDK-manual.pdf)、[CODE 定位](https://www.collaboraonline.com/blog/understanding-the-differences-between-code-and-collabora-online/) 与 [合作伙伴方案](https://www.collaboraonline.com/become-partner/)。

## 3　从现有模块演进

| v0.5 落点 | 首批改动 | 验收 |
|---|---|---|
| [client-writing.js](../../plugins/dsh-plugin-feasi-archive/lib/client-writing.js) 的单块文本框、保存和采纳按钮 | 保留 DSH 宿主和 RPC。把单块编辑替换成按节挂载的 Tiptap，前端产物本地打包。锁定 3.x 同系列依赖，复用宿主 React，禁止加载第二份 React | 输入法组合输入、撤销、复制和切章不丢字。保存冲突保留本地草稿，明确让用户选差异 |
| [writing_harness.py](../../services/feasi-engine/writing_harness.py) 的生成、人工保存和补丁 | 生成写候选版本，失败保留上一份有效正文。人工写入、补丁、局部重算和重生成共用同一个发布版本。拒绝旧建议覆盖后来修改 | 36→48 后整节重写仍为 48。人工保存后再点旧建议，返回版本冲突且正文不变 |
| [writing_verifier.py](../../services/feasi-engine/writing_verifier.py) 和 [xref_engine.py](../../services/feasi-engine/xref_engine.py) | 从结构解析引用和依赖，校验结果绑定完整稿件摘要。明确标准版次，数字、单位与否定词差异不得凭相似度通过。表格单元格同样追踪来源 | 测试引句“五层”改“六层”或切换到库中不存在的年份必须失败。正文、表和结论同时更新 |
| [docx_publisher.py](../../services/feasi-engine/docx_publisher.py) 与 [server.py](../../services/feasi-engine/server.py) | 保留 OOXML 和批注基础。旧导出改为审阅入口。新增正式稿发布动作，统一服务端判定，模板与导出清单入档 | 无正文、混用底账、旧审校记录和待采纳建议都无法得到正式稿 |

### 3.1 编辑数据结构

**一份可写正文。** 新稿在服务端存受限的、带版本号的块结构。首个迁移器把已有 `markdown_tpl`、`owner`、`locked`、`slot_refs_json` 和结论解析成领域节点，保留现有 `block_id`。旧稿影子转换后，逐节比对投影文字、公式、引文、表、顺序与锁。无法无损解析的块只读保留原文，标出人工迁移项。切换以项目为单位，保留旧版只读快照。旧 Markdown 和前端 JSON 只能从当前结构投影，禁止双向分别保存。

| 对象 | 持久化信息 | 交互与写入权限 |
|---|---|---|
| 段落、标题、列表 | `block_id, version, owner, locked, content[]` | 拆分时首段沿用原 ID，后段获新 ID。合并登记旧 ID 对应关系。跨项目粘贴去除绑定，重新选来源 |
| 指标 `slotRef` | `key, unit, format, scope`，派生值同时记录公式身份 | 行内原子节点。点击看来源、版本及影响范围。改值走底账命令，派生值只能改输入 |
| 引文 `citation` 与判定 `verdict` | 规范版本、条号、证据 ID、页码、摘录哈希、适用对象、依赖清单 | 点击定位原页。按单体或学段分别判定。总楼层与教学用房最高所在层分开，只有前者时保留缺项 |
| 留白 `blank`、动态表 `derivedTable` | 缺项及责任方，或表 ID、列口径、行键和单元格依赖 | 填资料触发推演与候选补丁。派生表不可任意改值，手工表保留单元格身份 |
| 批注和建议 | 独立记录 `thread_id, base_hash, block_id, range, quote_hash, author, status`，补丁另存候选内容和依据 | 用 decoration 与侧栏渲染。评论解决、接受建议和批准交付是三个独立动作，不把红绿建议混入正文 |

每次编辑事务映射选区与批注范围，跨版本用稳定块 ID、上下文摘录和偏移复位。多处匹配或锚点已删，转入待定位队列。移动段落保留 ID，复制生成新 ID。前端只挂载当前节，其余章节展示服务端摘要，长表按行预览。AI 接收受影响块的只读投影和允许修改的字段，返回结构补丁，拒绝任意 HTML 或整本覆盖。

### 3.2 版本、并发与协作

1. 写作视图绑定 `project_id + document_id + draft_version + ledger_version` 和服务端返回的摘要。技术方案、公式、证据集、行业包、模板及编译器的变化均纳入清单摘要。底账指纹取自冻结快照。比较实时事实时应对同一组会影响交付的字段做规范化投影，剔除时间和操作人等无关变化。
2. 用户提交改值后先显示影响预览，明确新旧值、受影响章节、锁定段落及需复核结论。确认后由服务端生成不可变新底账和工作稿，同一操作内推进版本。锁定段保留原文并标为待处理。目录、未改段落和附表一并重新判定依赖，只有验证无影响才允许沿用旧内容并绑定新版本。尚未冻结的变化应明确显示，旧快照仅能作为注明版本的审阅稿。
3. 补丁保存原稿摘要、块版本和块摘要。接受时服务端重新检查身份、项目访问、绑定关系、`pending` 和版本。候选稿先在事务外机检并按风险定向盲审，复核回执绑定候选摘要。事务内再次核对基线，条件更新必须同时命中单个块、单条建议、单个稿件头。任一失败全部回滚，返回 409 和当前版本。人工确认修改锁定块后仍保留锁。拒绝一张卡不能消掉其他卡引起的过期状态。
4. 失败或取消保留原稿。异步生成的结果永远带输入版本。切换章节或发生冲突时展示可重试的待合并项。写入请求记录幂等键，审计日志保留操作者、前后摘要、依据和理由。
5. 需要同节共编时按项目、稿件和节隔离 Yjs 房间。协同阶段编辑内容以 Yjs 更新流为准，服务端从确定的状态向量投影单个稿件快照。禁止另一路直接修改同节 JSON。审批、引用和底账更新仍由服务端处理。恢复历史版本新建工作稿和协同会话，旧客户端只读或重新载入，禁止断线旧更新覆盖。

### 3.3 发布策略与接口

建议插件增加 `writing.preflight`、`writing.exportReview` 和 `writing.publishFinal`，共用一个服务端发布服务。请求携带项目、稿件身份、预期摘要和幂等键，服务端根据权限与请求动作明确模式。老版 `writing.exportDocx` 在过渡期只对应审阅稿。申请正式稿失败时直接展示原因，避免自动切为审阅稿让用户误认提交成功。

| 条件 | 审阅稿 review | 正式稿 final |
|---|---|---|
| 跨项目、过期头、混版底账、清单变动、重复 ID、未知块类型 | 拒绝并要求刷新 | 拒绝 |
| 缺节、骨架、无有效正文、留白、过期块或未发布事实 | 允许，封面和页眉标明“审阅稿 · 不得报批”，附问题清单 | 拒绝并定位到章节与块 |
| V1–V7 缺结果或未全过、待复核引用、冲突、待处理建议、适用的盲审未完成、缺批准 | 允许并列明 | 拒绝 |
| 同版完整稿、校验通过、阻断项清零和授权人批准 | 保留批注供复核 | 编译正式稿，清除内部批注、修订和工作标记 |

[gate.py](../../services/feasi-engine/v2_publish/gate.py) 是服务端判定函数。它接受经过类型和权限验证的内部记录，不能直接把客户端 JSON 解包为判定依据。

- `Draft` 按输出顺序保存节和块。每块 `source` 为规范化正文结构串，`rendered` 为可交付语义投影，表、图和公式也要生成可验证的投影。服务端校验节点 Schema、显式缺项与派生变量。门禁只核对结构完整性及结果，不判断长文论证质量。
- `Head` 由数据库当前指针和生效大纲构造，`required_sections` 为本稿件全部选定章节的有序清单，包括选用的可选节。空大纲不能导出。工作稿与正式稿均以已冻结版本为基线。
- `Checks` 按稿件摘要聚合所有适用章节的最新检查、盲审、未闭环项和人工批准。缺记录、仍需人工核验或评审豁免未批均按未通过处理。批准记录在摘要之外关联，避免循环哈希。摘要由服务端独立计算，只用于校验版本，不能替代授权。
- `preflight(draft, head, checks, mode="final")` 返回 `allowed, blockers, warnings, draft_sha256`。例如 `EMPTY_SECTION:sec.03` 定位空节，`MISSING_OR_STALE_CHECKS` 要求重跑。界面将错误码映射为可点击中文提示。
- `patch_conflicts(draft, head, patch)` 返回非空原因则拒绝写入。首版保守要求整稿基线一致，可能打断不相关章节的编辑。后续有明确需求可按已证明独立的依赖子集重新定基，仍需重新校验。
- 独立参考实现不负责数据加载、执行 V1–V7、审批授权、原子更新、生成 DOCX 或 HTTP 接口。V1–V7 需要对同一快照全量运行，不能使用“上次通过”作当前证明。工作稿人工作业可先保存，所有未通过结果均不得晋升正式稿。

## 4　Word 交付和回读

**编译服务。** 发布前从不可变快照构造任务。采用经过验证的企业 DOCX 模板及固定样式映射。读取模板副本的 `styles.xml`、`numbering.xml`、节属性、页眉页脚和关系表，按锚点填充段落、分级标题、图题、表题、附表、交叉引用及目录域。保留章节起始页、横向附表、重复表头、合并单元格和段落避孤行设置。图片内嵌并使用独立关系 ID。严禁将模型原始 XML 或模板表达式原样写入。客户端 docx.js 预览只能作为审阅样稿。

**可追溯锚点。** 对每个块、表格及需定位的单元格分配稳定且在文档内唯一的短书签名，保留 `export_id → bookmark → section_id / block_id / row_key / cell_key / base_hash` 映射。避免把标点替换成下划线导致不同 ID 重名。审阅稿在 `word/comments.xml` 写批注，正文写对应起止范围和引用。[微软 Open XML 批注说明](https://learn.microsoft.com/en-us/office/open-xml/word/how-to-insert-a-comment-into-a-word-processing-document) 给出其关联方式。表格内的批注落到具体单元格段落。

**出件。** 先写临时不可见产物，检查关系完整性、锚点唯一性、占位符残留、表格与底账数值、审批件元数据和内部批注清理。用固定字体和渲染器产出 PDF 预览核查目录、页码、跨页表、图和页眉。实际打开 Word 抽验复杂页，记录客户端和字体版本。预览不保证与 Word 排版完全一致。正式模板或渲染环境变化时重跑样本。最终提交前在短事务内重读稿件头、权限、授权和待办，重新执行门禁并比较输入摘要。通过后登记制品摘要、模板版本、编译器版本、审批记录、产物位置和时间。若被并发修改，丢弃或隔离临时件，禁止更新可下载指针。历史已批准产物单独留档。

**回读。** 上传文件先做包结构、大小与解压限额、禁宏和外部关系检查。按原导出记录核对项目与版本。只读评论，正文改动及修订另列差异供人处理。按书签、文本范围和摘录确认归属，丢失、漂移及多处候选进入人工定位队列。系统批注按出件映射识别，不依赖作者名字。对重复上传按导出 ID、批注来源、锚点和文本指纹去重，修订过的批注创建新版本。未知作者和外部批注均作为待审资料，不自动触发执行或合入。

## 5　研发顺序与最小验收

| 次序 | 可演示的交付物 | 通过条件 |
|---|---|---|
| 1 | 在服务端接入版本和门禁 | 空节不能报批、旧卡不能覆盖、重生成不退回旧底账。未通过的候选可审阅但保留上一版有效稿 |
| 2 | 一节真实编辑与联动 | 中文输入、粘贴、撤销、切章、改数字、核引文和锁定段的建议全链路。打开两个窗口同时改同一块保留两版差异 |
| 3 | 试点审阅稿与正式模板样张 | 盲审有分歧时阻断正式发布。Word 批注落在正文、表格与跨段范围各做一次回读。回读两次无重复任务 |
| 4 | 全书、并发及故障回放 | 全部适用节齐全，目录与页码可复核。编译中途改事实或撤销批准，旧文件不能晋升正式稿。切换模板、字体、Office 宿主后跑版式回归 |

离线复核只依赖 Python 标准库，在仓库根目录执行以下命令。

```bash
cd services/feasi-engine
python3 -B -m unittest -v v2_publish.test_gate
```

测试覆盖两类导出、同版本内容漂移、旧审批、标题占位、过期建议、重复块、缺失检查、未冻结事实和混合底账。数据库事务竞态、Word 客户端兼容性、真实模型质量及长文交互性能另做集成验收。
