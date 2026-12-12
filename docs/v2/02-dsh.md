# ADR 02　DSH 界面参考与可选的显示适配器

**当前选择**　只参考 DSH 的 UI，业务结构按[方案 C 四视图](README.md)执行。离线原型不加载 DSH 运行时。下列插件调查和接入记录作为可选部署资料保留，任何宿主接口都不负责决定项目事实、波次或审核状态。当前四视图已测试独立页面和模拟嵌入。真实宿主截图记录的是上一版导航。

## 版本和可复核依据

2026-12-12 按指定基线 [dsh-v0.2.3-alpha.4](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.3-alpha.4) 核对，标签对应 [da0d984](https://github.com/deepseek-ai/deepseek-harness/commit/da0d9842537f4ce472691d53ad9467eaa5a0b0a8)。[官方 CLI 清单](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.3-alpha.4/apps/cli/package.json) 与 [npm 发布记录](https://registry.npmjs.org/@deepseek-ai%2fdsh/0.2.3-alpha.4) 均列为 MIT，要求 Node `^24.22.3 || >=26.13.1`。核查机默认 Node 为 24.13.0，可执行本包独立测试，未用其启动真实 DSH。旧插件声明的最低版本不能说明运行中服务的实际版本。

[官方组合包说明](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.3-alpha.4/docs/user/develop/basic/publish.zh.md)规定了配置层的顺序。[加载器的版本检查](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.3-alpha.4/packages/boot/app-boot/README.zh.md#profiles)优先看 `engines.dsh`，缺失时使用 DSH 相关 peer 范围，预发布版本也参与匹配。新包锁定精确版本。能通过声明检查只说明允许加载，实际接口和行为仍要测试。

## 官方复用清单

以下包都来自上述标签，清单均为 `0.2.3-alpha.4`、MIT。表中省略统一前缀 `@deepseek-ai/`，链接指向对应官方包。尽量使用 Web profile 已有的服务，避免重复挂载。

| 包 | 选择 | 适用边界 |
|---|---|---|
| [dsh-web-app](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/bundle/web-app) 与 [dsh-client-ui-react](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/client/ui-react) | 宿主复用 | Web 负责页面和模块表。面板通过宿主的 React 注册，静态演示在单独的文档内运行。 |
| [dsh-client-ui-slots](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/client/ui-slots)、[dsh-client-ui-layout](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/client/ui-layout)、[dsh-client-ui-sidebar](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.3-alpha.4/packages/client/ui-sidebar/README.zh.md) | 已对接注册接口 | 根面板 `main` 的 key 与 `sidebar.panellist` 的 id 相同。按[官方面板实现](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.3-alpha.4/packages/client/ui-plugin-manager/src/client/index.ts)注册，保留会话和旧面板。 |
| [dsh-client-connection](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.3-alpha.4/packages/client/connection/src/rpc.ts) | 已对接 RPC 契约 | Host 当前只回传受限预览地址。业务接口须另行核验用户及项目权限。 |
| [dsh-client-ui-sidebar-documentpreview](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/client/ui-sidebar-documentpreview) 与 [dsh-tool-document](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/document/tool-document) | 候选复用 | 已授权文件的 PDF、Office 预览和版式复核。可研条文定位、Word 批注映射、正式导出由业务服务保留。预览涉及的字体和页面偏移须用样本比对。 |
| [dsh-action-cards](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/interaction/action-cards) 与 [dsh-user-approval](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/interaction/user-approval) | 下一阶段 | 卡片用于打开差异。一次性工具审批可由机器或人应答，正式业务签批仍需验证具名人工决策。超时、取消、无法应答均不写入。 |
| [dsh-jobs-local](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/jobs/jobs-local) | 按需 | 适合进程内进度、等待和取消。持久化任务及重启恢复由引擎按业务任务 ID 管理。 |
| [dsh-mcp-client](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.2.3-alpha.4/packages/mcp/mcp-client) | 暂缓 | 未来其他客户端需要同一检索能力时再提供受控 MCP 服务。首期优先沿用现有只读工具，避免两套权限和命中口径。 |

## 社区插件比较

以下按仓库固定提交的清单筛选，未安装或执行第三方代码。许可证为包清单声明，商业采用还需复核随包资产及传递依赖。

| 候选包 | 版本与许可证 | 与基线关系 | 结论 |
|---|---|---|---|
| [@jiaoqsh/dsh-document](https://github.com/jiaoqsh/dsh-document/blob/b99076f1eba6653a9cd5da5897bddada46f98ceb/package.json) | 0.1.3 · MIT | `>=0.1.0-rc.6 <0.3.0` 覆盖基线，未实测 | 首选离线对比候选。可将多种资料转为 Markdown 给模型，需比对页码、表格、脚注和 OCR 缺失率。原件与页级证据仍保留。 |
| [deepseek-harness-office](https://github.com/Qithird/deepseek-harness-office/blob/db217442f62ac476467c0b6f49f938ab3bac4fca/package.json) | 0.1.0 · MIT | 未声明 DSH 范围 | 暂缓通用 Office 写工具，避免绕开人工锁和报批审查。 |
| [dsh-file-download](https://github.com/lorsabyan/dsh-file-download/blob/fa83d2d1f089b5107eeb7832b86c716605392d37/package.json) | 0.2.0 · MIT | 只列 Node 要求，DSH 兼容性待测 | 暂缓直接下载入口，保持按项目授权、按版本出件的单一路径。 |
| [dsh-plugin-mermaid](https://github.com/kolawong/dsh-plugin-mermaid/blob/b6325e672e7e05a1402e04134afa3dfaea8a2d5c/package.json) | 1.0.0 · MIT | 声明 Cordis、Schemastery peer，未锁 DSH | 可实验展示推演依赖图。正式结论由公式和引用记录产生，图表只展示结果。 |
| [@fylar/dsh-fylar-office-editor](https://github.com/FylarOpen/dsh-fylar-office-editor/blob/263bedfb3103831ab561f437c36b50bd9062f6f2/package.json) | 0.1.6 · 指向自带 SDK 许可条款 | DSH peers 为通配符，未实测 | 暂缓。须单独确认 SDK 嵌入与再分发权限，不能仅凭公开源码认定可商用。 |

## 服务器接入

服务器已使用独立侧栏、同源页面、认证桥和私有 Unix 服务，见[服务器说明](server.md)。下文保留旧的静态演示及设计评审记录，便于复现。

## 本机预览适配器的边界

[独立组合包](../../plugins/dsh-plugin-feasi-workbench/dsh/README.md)与旧的 `feasi-archive`、`feasi-auth` 并存。新包不改上游、不覆盖旧插件、不读取旧服务配置。Host 在独立通道 `/feasi-workbench-v2` 只接受 owner 的空参 `preview` 请求。浏览器点击后才加载本机示例。拒绝远程宿主、非法地址和不支持无凭据嵌入的浏览器。

宿主通过 `http://localhost:端口` 打开，子页面默认 `http://127.0.0.1:4173`。因脚本、存储及下载需求，限定不同本机主机名，并启用 [sandbox](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/iframe#sandbox)、来源地址抑制和 [credentialless](https://developer.mozilla.org/en-US/docs/Web/API/HTMLIFrameElement/credentialless)。嵌入版的存储随宿主页面生命周期结束而清除。静态预览只放虚构材料，模型、引擎、真实文件和签批状态均不通过 iframe 传递。

### 生产接入建议

1. **身份和项目范围。** 正式界面作为原生组件运行。Host 根据已认证 Peer 映射服务端 actor，验明 session 归属与项目成员关系。服务端绑定 `actor_id / session_id / project_id / scope_version`，以项目授权、操作权限及会话范围的交集作为有效权限。全局面板必须显式选项目，切换时取消旧请求、清空旧缓存，按新范围加载。拒绝未知身份及跨项目文件、块、建议卡、任务和导出记录。DSH owner 身份不自动拥有业务签批权。
2. **先做只读影响预览。** [旧插件的六个工具](../../plugins/dsh-plugin-feasi-archive/lib/index.js#L1098-L1324)覆盖标准、参考、对标、底账、节点和简报。复用前统一注入身份，消除缺身份时的系统用户回退。新增预览操作接收拟调整值和基准版本，在隔离快照中计算差异，返回证据、受影响块、人工锁、强条风险和预计费用。预览不调用真实写入接口。
3. **把决定绑定到具体差异。** 例如将 36 班改为 48 班。以 v1 为基准显示新旧数值、表格和锁定段原文。用户可取消或逐项采纳。服务端保存签批人、范围、版本、差异摘要、有效期和幂等键。只允许获授权的人在可信工作台确认，聊天文本和模型卡片仅能打开预览。
4. **提交与复核。** 引擎重验身份、版本与差异摘要，过期或底账变化则返回冲突并重新预览。用事务提交新版本及审计记录，锁定段保留旧文并列建议。原校验结果失效，变更相关章节重算并复核。含空章、未决冲突或旧版本结果的文件只允许输出带标识的审阅稿。

## 测试、升级与回退

本次独立注册测试 4 项全部通过。模拟 DSH 宿主使用真实 React 和 Chrome，分别加载了最小示例和父目录构建的单文件工作台，确认子页面没有收到模拟宿主 Cookie 或 Referer，临时存储可读写。打包预检包含 5 个文件。真实项目权限和线上升级仍待验证。

已在隔离的临时 HOME 和 DSH_HOME 中使用 Node 24.22.3、pnpm 11.4.0 与官方 DSH CLI 0.2.3-alpha.4 验证本地压缩包。Web profile 添加成功，`--dump-config` 显示预期入口及演示地址，卸载后配置逐字节恢复。附加检查 `--dump-config-schema` 在有、无本插件时均报告相同的 Loader tree carrier 错误（221–224），因此未通过完整 schema 检查。

**历史验证，基于 96036f5。** 临时环境启动 DSH Web 后，从侧栏加载新版工作台，核对四个模块与 48 → 49 → 48 班试算。嵌入地址以 `#dsh-embedded` 标识布局，保留唯一的宿主导航。子页没有收到 Cookie、Authorization 或 Referer。该标记只控制显示，不参与授权。没有登录业务系统或调用模型。空环境曾提示默认工作区创建失败，当前面板不依赖会话工作区。[实测画面](assets/dsh-web.png)与[复跑说明](../../plugins/dsh-plugin-feasi-workbench/dsh/README.md)可供核对。

- 运行[包内测试](../../plugins/dsh-plugin-feasi-workbench/dsh/test/bundle.test.mjs)和[浏览器测试](../../plugins/dsh-plugin-feasi-workbench/dsh/test/preview.mjs)。前者验证注册与拒绝路径，后者用本地 React 和模拟宿主检验点击前零加载、无 Cookie 和 Referer、临时存储可用。静态包构建后再以同一套测试替换示例页。
- 上线前在临时 DSH_HOME 中联调旧插件与新面板。先记录旧插件入口和六个只读工具，再添加新包，核查单一面板、权限拒绝、重启、卸载及旧功能回归。业务接入后补测两用户两项目隔离、切换会话时迟到响应、重复签批、版本冲突、撤销与降级导出。
- 每次升级固定 CLI、Web 组合包、Node 和业务插件版本。逐项对比官方升级说明、RPC 信封、Peer、模块加载与插槽，隔离环境通过后才更新版本约束。故障时先停用新包，恢复上一组锁定版本与 profile 配置，确认原面板可用。独立预览不迁移数据库，卸载无需回滚业务数据。
