# 可研工作台 2.0 的 DSH 预览入口

本目录是独立的 DSH Web 组合包，名称为 `dsh-plugin-feasi-workbench`。父目录负责生成静态工作台。两者分开发版，安装本包不会启动 Vite、Python、旧插件或模型。这里没有真实项目数据通道、登录、审批、业务写入或报批能力。

## 本地验证

在本目录执行 `node --test test/*.test.mjs` 可离线检查包声明、Host 鉴权、浏览器模块注册、面板联动和 iframe 限制。只需要 Node，自带的测试替身实现了必要的 Cordis 与 React 接口。执行 `npm pack --dry-run --ignore-scripts` 可预览打包内容。

带浏览器的测试借用父目录安装的 Playwright、React 和 Vite 的 esbuild 依赖。默认使用 Chrome，可用 `PW_CHANNEL` 指定本地可用的 Chromium 通道。浏览器测试在内存中模拟 DSH 加载器和两个站点，无须监听端口。

```sh
node test/preview.mjs --fixture
(cd .. && npm run build)
npm run test:preview
```

第一项加载最小示例。最后一项读取父目录的单文件 `dist/index.html`。两者均不等于真实 DSH 主机验收。

## CLI 验证范围

已在隔离的临时 HOME 和 DSH_HOME 中使用 Node 24.22.3、pnpm 11.4.0 与官方 DSH CLI 0.2.3-alpha.4 验证本地压缩包。Web profile 添加成功，`--dump-config` 显示预期入口及演示地址，卸载后配置逐字节恢复。附加检查 `--dump-config-schema` 在有、无本插件时均报告相同的 Loader tree carrier 错误（221–224），因此未通过完整 schema 检查。真实 DSH Web 服务与模型均未启动。

## 在隔离环境验证实际加载

目标版本为 [DSH Web 0.2.3-alpha.4](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.3-alpha.4)。CLI 要求 Node `^24.22.3 || >=26.13.1`。下列步骤仅用于有兼容 CLI 的本地测试环境，未在生产 profile 执行。

1. 在父目录构建单文件，执行 `npm run preview`，只监听 `127.0.0.1:4173`。使用无其他服务、无真实数据的测试环境。若须改端口，打包前将 `cordis.patch.yml` 中 `previewOrigin` 和预览服务端口一起修改。只接受 `http://127.0.0.1:端口`，范围 1024 到 65535，不含路径、参数或尾斜杠。
2. 在本目录单独打开测试终端。以下命令使用全新的临时 DSH_HOME，保持既有 profile 不变。安装依赖可能需要访问 npm。运行前检查可执行文件的版本。

   ```sh
   export DSH_HOME="$(mktemp -d)"
   dsh --version
   dsh plugin --profile web add "$PWD"
   dsh --profile web --dump-config
   ```
3. 在本机检查配置中仅出现一个 `feasi-workbench-v2`，不要分享配置输出。确认 Web 组合层存在，再用该终端的 `dsh web` 打开测试宿主。使用 `http://localhost:宿主端口` 访问。点击“可研工作台 2.0”，核对本地地址后再打开演示。如果宿主只允许通过 127.0.0.1 访问，请改用独立静态预览。
4. 停止测试宿主后，在同一临时环境执行 `dsh plugin --profile web remove dsh-plugin-feasi-workbench`。复查配置，重启后侧栏应无此入口。停止独立的静态预览进程。

## 隔离约束

- DSH 的 owner Peer 只可查询演示 origin。浏览器不向 iframe 填入宿主凭据、URL 参数、项目或会话数据，不接收跨窗口写入命令。
- 宿主仅接受本机 HTTP 的 localhost 或 [::1]，演示固定为 127.0.0.1。端口差异不足以隔离 Cookie。iframe 必须支持 `credentialless`，启用脚本、原点存储与下载，关闭来源地址传递。宿主刷新后嵌入版临时数据会清空。要验证持久化请直接访问独立静态工作台。
- 仅在受信的本地静态服务上运行示例，禁止跳转。端口被其他应用占用时应停止测试。若 CSP 阻止加载、浏览器缺少能力或身份不符，保留限制，转到独立静态版。没有设计远程演示、共享链接、桌面端或生产托管。
- [插件选型、后续业务接入和验收计划](../../../docs/v2/02-dsh.md)
