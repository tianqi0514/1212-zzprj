# 推演写作 2.0　可研报告工作台整体设计

2026-12-12　·　设计评审稿与可运行预览　·　基线 [v0.5.0 / cdfd74c](https://github.com/tianqi0514/1212-zzprj/tree/cdfd74c81c7f7c982eeff5b70c9d07fb01890add)

**建议在原仓库开发 2.0，重做咨询师的项目工作区，保留已验证的业务资产。** 用户打开一份可编辑的可研，直接点数字看依据、比较方案、保留总工的意见。交互沿用 DSH 的视觉和导航习惯，项目服务控制事实、计算、版本和审批，模型负责在限定证据内写作。

[运行原型](../../plugins/dsh-plugin-feasi-workbench/README.md)　·　[产品流程](01-product.md)　·　[技术选型](02-dsh.md)　·　[研发工单](08-delivery.md)　·　[验收用例](07-acceptance.md)

**设计依据**　[方案 C 工程架构](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/writing-harness-three-modes-and-hybrid.md#L30-L51) 确定编排与校验。[同仓工作台原型](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/writing-harness-workspace.html#L231-L255) 确定用户看到的四个视图。[共编与变更审计](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/expert-pack-audit-and-optimization.md#L287-L339) 补充渐进写作与补料方式。DSH 和 1.0 仅作为视觉、导航层次和操作密度的参照。打开独立 HTML 即可运行，不需要安装 DSH。

![方案 C 共编首页](assets/writer.png)

| 顶栏入口 | 可直接体验 | 还要接入 |
|---|---|---|
| [报告共编](assets/writer.png) | 从第五章正文开始。点数字看依据，点引文看出处，切到「大纲」盘点指标，在留白处预览补写 | 模型生成、段落级保护和完整稿验收。原型按章锁定 |
| [项目事实](assets/matrix.png) | 点整行查来源、试改数值，单项可锁定。「确认本版」汇总已发布数据和章节分工，核对后一次确认 | 数据库签署、批量提取、多方冲突裁决与专业核准 |
| [技术标准](assets/standards.png) | 从 4 条常用条文查起，常用未命中时自动扩至 9 条合成样册。可查适用范围、核对摘录和返回关联章 | 标准原件、专家核准的适用清单与条文编译 |
| [三波次审校](assets/waves.png) | 确认本版后自动按第 2–5 章、6–9 章、1 和 10 章检查。可对比历版底账、处理锁定稿差异、查看 V1–V7 检查范围 | 真实章节生成、模型升级、盲重推、历史正文逐块比较与正式发布 |

四个入口沿用方案 C 的富媒体共编工作台、项目事实矩阵、技术标准库和三波次与差异审计（Diff-Audit）。在「项目事实」打开「详细试算」，在「报告共编」下载客户提资单和 Word 审阅稿。左侧「项目待办」直达审校交付，点待补项旁的章号即可填写资料。

## 一次决定，怎样传到整本报告

一个虚构中学原拟 36 班，评审希望比较 48 班。每班 50 人，保持地上建筑面积 28,000 ㎡、地上建安单价假设 5,500 元/㎡。在「报告共编」右侧试算，切到「项目事实」可继续调整。点「预览变更」核对决策依据，确认发布前正文沿用 36 班。

| 看哪里 | 原版 | 试算 | 为什么 |
|---|---:|---:|---|
| 学位 | 1,800 个 | 2,400 个 | 班数乘班额 |
| 生均地上面积 | 15.56 ㎡/生 | 11.67 ㎡/生 | 增加学位后需复核空间，尚不能判断达标 |
| 地上建安费 | 15,400 万元 | 15,400 万元 | 计价面积与假设单价未变。若另改为 5,600 元/㎡才变为 15,680 万元 |

**发布后再检查。** 发布 v2 会更新关联数值和指标表。到「三波次审校」点「确认本版并检查」，核对后点「确认使用本版」。锁定章仍保留旧值，先[看逐项差异](assets/compare.png)，点「确认合入当前值」后自动继续检查，手写内容和章节锁保留。总平面、教学用房、运营负荷和风险仍需专业复核。审阅稿可披露缺项，不能混用新旧底账。

## 五项决策

| 议题 | 首选 | 复用与自研分界 | 改变决策的条件 |
|---|---|---|---|
| 旧应用还是新应用 | 同仓独立工作台，按项目切换 | 沿用认证、归档、原件、抽取器、专业包、SQLite 与 Python。重做项目交互、写入路由、版本和审批约束 | 实测存在不能隔离的权限或写入路径时，先停写，独立切出项目服务 |
| DSH 参考范围 | 仅参考外观、侧栏和导航。工作台可独立运行 | 方案 C 定义视图、编排、模型路由和校验。旧插件保留为可选显示适配器 | 可选宿主升级只单独回归显示与隔离，不影响业务规则 |
| WeKnora | 保留本地精确检索，WeKnora 做可关闭的语义检索试验 | 用开源服务找候选。自己维护来源映射、授权、原件验证、定额与引用签发。关闭旁路照常写作 | 120 道质量题与 30 道反例达到[知识验收](03-knowledge.md)，且运维投入有收益 |
| 编辑与 Word | 浏览器内用 Tiptap 3 / ProseMirror，Word 做送审、批注与交付 | 输入法、选区、撤销、文档结构复用开源组件。自研指标、引文、留白、锁段、变更建议和版本。模板化 DOCX 编译独立于编辑器 | 若客户要求原生复杂 Word 同文共编，优先验证 Word 加载项或可嵌入 Office 引擎 |
| 模型与正确性 | 方案 C。程序管理依赖和验证，模型按节形成建议 | 复用原双模型路由和三波次设计，补预算、盲重推与差异验收。财务公式、适用性和签发由可追溯规则及人工决定 | 模型切换须重跑封存样本，基础编辑和复算不依赖模型在线 |

**哪种交互更丰富取决于工作对象。** 点一个学位数追到原表、拖选一段要求补依据、逐项合入参数变更，这些操作更适合富文本节点。要求按最终页码审阅、保留复杂分节、表格跨页、批注和修订时，交给 Word。选择编辑器、选择编译器和选择交付客户端是三个独立决定。详见[六种方案对照](04-editor-office.md)。

## 目标架构

```mermaid
flowchart TB
    DSH["DSH 与 1.0 的界面风格"] -.-> UI["方案 C · 报告共编 / 项目事实 / 技术标准 / 三波次审校"]
    UI --> Host["应用接入层 · 会话身份和项目范围"]
    Host --> Service["项目服务 · 权限、预览、幂等命令、版本"]
    Service --> Archive["归档与证据 · DocIR / 原件 / FTS5"]
    Service --> Calc["已核事实、规则和冻结底账"]
    Service --> Edit["结构化稿件 · 版本 / 锁 / 建议"]
    Archive -. 可选召回 .-> WK["WeKnora · 授权的候选片段"]
    Calc --> Tasks["按节装配、写作、校验、盲审"]
    Archive --> Tasks
    Tasks -->|仅提交候选| Edit
    Edit --> Gate["同版检查、复核、批准"]
    Gate --> Files["审阅稿 / 正式稿与清单"]
    Service --> DB[("archive.db 与受控文件存储")]
```

**三个版本各司其职。** 工作修订防止并发覆盖，冻结底账决定用哪组数据和依据，稿件版本决定签的是哪些文字与表格。模型返回的建议必须声明原稿基线。底账、正文、引用、模板或核准规则变化后，旧批准不能直接用于新的正式制品。项目只有一个生效写入口。

## 文档地图

| 文档 | 用来决定什么 |
|---|---|
| [01 产品与交互](01-product.md) | 角色、项目首页、最小提资、三类核对、局部变更、人工保护和异常恢复 |
| [02 DSH 插件](02-dsh.md) | 官方与社区包、版本、许可、宿主集成、身份传递、真实 CLI 验证范围 |
| [03 知识与 WeKnora](03-knowledge.md) | 归档和检索如何分工、四个旧接口缺口、授权和撤销、对照试验 |
| [04 编辑器与 Office](04-editor-office.md) | 富文本和 Office 的取舍、块与锚点、模板编译、批注往返、授权边界 |
| [05 数据与迁移](05-data.md) | 14 张增量表、事务、旧项目只读、迁移试验和数据保护 |
| [06 Harness 执行与 API](06-harness.md) | 跨章依赖、预算、模型路由、盲审、V1–V7、请求与失败处理 |
| [07 测试与验收](07-acceptance.md) | 咨询师操作与复核凭据、[32 个合成用例](acceptance-cases.json)、对照与暂停条件 |
| [08 排期与运行](08-delivery.md) | 工单次序、工作量假设、外部成本、性能目标、上线与回退 |

## 如何落地你提供的 GitHub 设计

以下链接固定在 [discussion 的 08e1663](https://github.com/kenlinwei001-a11y/discussion/tree/08e1663dc1e64c929424c4062b5c83eeda80b3cb)。框架原则和本仓库工程取舍分别记录。

| 设计来源 | 采用与调整 |
|---|---|
| [方案 A 的增量影响与审批](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/writing-harness-architecture.md#L74-L117) | 保留从输入到章节的影响分析、决策和回退。用结构化块和表格锚点定位，长文编辑后仍可追溯 |
| [方案 B 的七项检查](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/writing-harness-minimalist-claude-code.md#L416-L459) | 采纳逐字引文、数字来源、缺口、证据分级、结论、覆盖、锁。结论按相同适用对象比较，避免误报 |
| [方案 C 的编排与模型验收](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/writing-harness-three-modes-and-hybrid.md#L173-L273) | 采用 28,000 token 七项预算、两次修复一次升级、独立重推。楼层反例要分清总层数和房间所在层 |
| [专家包审查](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/expert-pack-audit-and-optimization.md#L137-L153)与[渐进式共编](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/expert-pack-audit-and-optimization.md#L287-L344) | 保留行业包配置。项目事实只在数据库决定一次。按骨架、核心、齐备逐步写，补料后局部重算 |
| [原交互草案](https://github.com/kenlinwei001-a11y/discussion/blob/08e1663dc1e64c929424c4062b5c83eeda80b3cb/docs/writing-harness-workspace.html) | 目录、正文、助手同屏。用实际编辑器、可重算指标与 Word 下载验证路径，演示阈值不充当规范 |
| [客户纪要](../客户纪要驱动优化项清单-1125.md)与[现有架构](../系统总体架构与两步设计方案.md) | 资料区分必须提供和可推导，标准按用途分流，同表不一致、同名异口径、因果变化分别处理 |

## 代码与验证范围

| 交付 | 本次已验证 | 下一步 |
|---|---|---|
| [React 工作台](../../plugins/dsh-plugin-feasi-workbench) | 13 项 Node 测试含 M01–M04，16 项 Chrome 测试覆盖离线窄屏、补料草稿、撤销、跨页试算、核对后返回导出和 DOCX 内容 | 仍是十章合成短稿。接入脱敏项目、后端保存和专业复核 |
| [DSH 预览包](../../plugins/dsh-plugin-feasi-workbench/dsh) | 4 项注册测试，另有模拟宿主浏览器加载。官方 CLI 成功添加、读取配置与卸载。上版曾在真实隔离 Web 验证加载。本版独立运行，另测模拟嵌入 | 有无插件时配置结构检查均报 Loader tree carrier 错误。业务身份和真实服务未联调 |
| [可选检索](../../services/feasi-engine/v2_knowledge) | 12 项离线测试，默认关闭外部传输 | 真实 WeKnora 上传、撤权及召回质量待测 |
| [发布策略](../../services/feasi-engine/v2_publish/gate.py) | 11 项独立测试 | 前后端未连接。需服务端权限、审批、全书验证和原子发布 |
| [SQLite 参考结构](../../services/feasi-engine/v2_schema) | 7 项内存测试 | 未迁移真实库。先在授权副本演练 |
| [上下文预算](../../services/feasi-engine/v2_harness) | 8 项测试，使用合成计数器 | 未接真实分词器或模型，费用与效果未测 |

在仓库根目录复跑。环境要求见[运行说明](../../plugins/dsh-plugin-feasi-workbench/README.md)。

```bash
(cd plugins/dsh-plugin-feasi-workbench && npm ci --ignore-scripts)
bash scripts/check-v2.sh
```

**验收边界。** 独立测试和 32 个业务场景分开统计。M01–M04 已执行，其余 28 项待联调。本次无真实项目接入、部署、数据库改动或正式报批。下一步用一个脱敏北京学校项目走通第 3 章 → 5.2.2 → 5.2.3 → 第 7 章，联动第 9 章。先验一张定额表从原件到计算、正文、Word 再回原件的完整路径。
