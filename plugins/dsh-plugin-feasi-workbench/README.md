# 推演写作 2.0 · 可运行预览

[方案总览](../../docs/v2/README.md) ｜ [交互流程](../../docs/v2/01-product.md) ｜ [DSH 组合包](dsh/README.md) ｜ [试点验收](../../docs/v2/07-acceptance.md)

单独的 React + Tiptap 工作台。使用合成学校项目，可离线预览十章短稿、试算、查依据、锁定章节、保留人工段落和下载带标识的 Word 审阅稿。开发包和 DSH 入口分别构建。未接客户资料、账号、模型、生产服务或在线协同。请勿在预览里输入真实材料。

## 三分钟试用

从仓库根目录执行。使用 Node 22.19+ 的受支持版本或 Node 24，已用 Node 24.13.0 验证独立界面。正式 DSH CLI 版本要求独立，详见[插件选型](../../docs/v2/02-dsh.md)。

```bash
cd plugins/dsh-plugin-feasi-workbench
npm ci --ignore-scripts
npm run build
npm run preview
```

打开 [本地演示](http://127.0.0.1:4173)，或用 Chrome 直接打开 `dist/index.html`。静态单文件包含运行依赖，无需模型和服务器。开发热更新可用 `npm run dev`。用完后按 Ctrl+C 停止预览进程。

1. 在第 3 章点学位看公式，点引文看原资料，从比选意见选 48 班。中间仍按 36 班显示。右侧预览学位升到 2,400 个，地上建安费不变。
2. 在段尾手写一句评审意见，锁定本章。点“核对并发布”，填决策依据，生成底账 v2。查看第 1、3、7 章。第 3 章保留原值，混版时不能下载。
3. 返回第 3 章，点“核对差异”，确认合入当前值。正文与表格同步，保留评审意见。审校后下载 Word，核对页脚标识、版本、依据和待核清单。
4. 另试单价改成 5,600 元/㎡，第 7 章地上建安费变为 15,680 万元。查看第 3 章 48 班的来源仍指向 v2。左下角可重置本机示例。

## 验证

项目根目录运行 `bash scripts/check-v2.sh`。需要 Python 3.11（可设置 `PYTHON`，浏览器测试还使用 `python3` 解析 DOCX）、支持 JSON 函数的 SQLite、Node、原型依赖及 Chrome。若已装 Playwright Chromium，可以尝试 `PW_CHANNEL=chromium`。确保 4173 未占用。

| 命令（在本包目录） | 范围 |
|---|---|
| `npm test` | 纯函数、修订、舍入、手写数值和仓库内 M01–M04 |
| `npm run test:browser` | 编译、真实 Chrome、编辑与复制、比选、锁定、刷新、单文件窄屏、解析下载文件 |
| `cd dsh && npm test && npm run test:preview` | 插件注册与模拟宿主加载真实构建文件 |
| `npm run build` | TypeScript 检查并生成单个 HTML |

## 实现与边界

- [domain.ts](src/domain.ts) 固定合成材料、计价假设和范围。金额按正数四舍五入。仅能一次变更一个限域整数，复杂定额和规则应由服务端计算。人工数量提示是启发式检查，可能遗漏或误报。表格由底账生成。
- [editor.tsx](src/editor.tsx) 支持段落、二级标题、加粗、斜体、撤销、重做和行内取值与引用。章节锁保护当前版本。切节或锁定会重建编辑器，撤销链仅在当前编辑会话有效。
- [main.tsx](src/main.tsx) 使用浏览器本地存储，不具备多人版本仲裁、身份校验或备份能力。文件模式持久化取决于浏览器。DSH 嵌入预览使用隔离的临时存储。不同打开方式之间不共享草稿。
- [word.ts](src/word.ts) 用 docx 生成 OOXML 审阅稿。下载的 Word 供单向复核，不保证与浏览器等分页。服务端[发布策略](../../services/feasi-engine/v2_publish/gate.py)尚未连接前端。正式导出、审阅意见回流和专业核验均待集成。

构建物不纳入 Git。构建时 [notices.mjs](notices.mjs) 将锁文件中运行依赖的许可声明写入 HTML 内的 third-party-notices 模板。对外分发前另行核对。
