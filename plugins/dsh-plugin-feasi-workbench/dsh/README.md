# 推演写作 2.0 的 DSH 入口

[服务器模式](../../../docs/v2/server.md)使用同源 `/writing-v2/`、宿主身份和独立项目服务。由 `scripts/dsh-v2/package.sh` 生成服务器安装包。可用 `node test/mounted.mjs` 在临时环境验证受控代理、项目与下载。

## 默认开发预览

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

## 已验证的范围

本目录是可选的界面适配器。当前方案 C 四视图在独立浏览器与模拟嵌入环境验收。下述真实宿主记录来自前一版布局（96036f5），便于回归时对照。

在隔离的临时 HOME 和 DSH_HOME 中，使用 Node 24.22.3、pnpm 11.4.0 与官方 DSH CLI 0.2.3-alpha.4 进行了两次验证。

- **安装与卸载。** Web profile 添加本地压缩包成功，`--dump-config` 显示预期入口及演示地址，卸载后配置逐字节恢复。附加检查 `--dump-config-schema` 在有、无本插件时均报告相同的 Loader tree carrier 错误（221–224），因此未通过完整 schema 检查。
- **真实宿主。** 启动独立的官方 DSH Web，在 Chrome 通过侧栏打开本机静态工作台。默认显示立项推演，未出现重复的宿主侧栏。资产归档、立项推演、报告写作、审校交付均可切换。试算班数从 48 增至 49 再改回 48。静态页请求未收到 Cookie、Authorization 或 Referer。测试使用合成数据，未登录、未调用模型或连接业务系统。空环境首次进入可能提示无法创建默认工作区，此次预览不依赖会话工作区。

## 在隔离环境验证实际加载

目标版本为 [DSH Web 0.2.3-alpha.4](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.3-alpha.4)。CLI 要求 Node `^24.22.3 || >=26.13.1`。下列步骤仅用于有兼容 CLI 的本地测试环境，未在生产 profile 执行。

1. 在父目录构建单文件，执行 `npm run preview`，只监听 `127.0.0.1:4173`。使用无其他服务、无真实数据的测试环境。实测时用独立目录中的 `dist/index.html` 副本和 46173 端口。若须改端口，打包前将插件副本 `cordis.patch.yml` 中的 `previewOrigin` 和静态服务端口一起修改。只接受 `http://127.0.0.1:端口`，范围 1024 到 65535，不含路径、参数或尾斜杠。
2. 在本目录单独打开测试终端。确保 PATH 能找到上述版本的 Node、pnpm 和 DSH。以下命令清空继承的用户环境，以临时目录作为 HOME、DSH_HOME 和宿主工作目录。运行前检查两个端口空闲。安装依赖可能需要访问 npm。

   ```sh
   work="$(mktemp -d)"
   mkdir -p "$work/home" "$work/dsh-home" "$work/empty" "$work/tmp"
   cp -R "$PWD" "$work/plugin"
   cd "$work/empty"
   env -i HOME="$work/home" DSH_HOME="$work/dsh-home" TMPDIR="$work/tmp" \
     PATH="$PATH" LANG=en_US.UTF-8 /bin/sh -eu -c '
       node --version
       dsh --version
       bundle=$(npm pack ../plugin --ignore-scripts --silent)
       dsh plugin --profile web add "$PWD/$bundle"
       dsh --profile web --dump-config | grep -E "feasi-workbench-v2|previewOrigin"
       dsh web --host 127.0.0.1 --port 46174 --no-open \
         --public-url http://localhost:46174 --trusted-host localhost
     '
   ```
3. 确认仅有一个 `feasi-workbench-v2`。使用终端给出的本机启动链接，勿分享该链接或启动日志。阅读预览版提示并继续，关闭可选登录对话框。点击“推演写作 2.0”，核对地址后点击“打开本地演示”。确认宿主侧栏保留、子页没有第二套宿主导航、试算可增减，正式底账保持不变。
4. 停止宿主后执行 `env -i HOME="$work/home" DSH_HOME="$work/dsh-home" PATH="$PATH" dsh plugin --profile web remove dsh-plugin-feasi-workbench`。停止静态预览并清理本次临时环境。请勿在默认用户 profile 上执行卸载。

## 隔离约束

- DSH 的 owner Peer 只可查询演示 origin。浏览器仅附加固定片段 `#dsh-embedded`，用于告知工作台已有外层导航。该片段没有鉴权作用。浏览器不传递宿主凭据、查询参数、项目或会话数据，不接收跨窗口写入命令。
- 宿主仅接受本机 HTTP 的 localhost 或 [::1]，演示固定为 127.0.0.1。端口差异不足以隔离 Cookie。iframe 必须支持 `credentialless`，启用脚本、原点存储与下载，关闭来源地址传递。宿主刷新后嵌入版临时数据会清空。要验证持久化请直接访问独立静态工作台。
- 仅在受信的本地静态服务上运行示例，禁止跳转。端口被其他应用占用时应停止测试。若 CSP 阻止加载、浏览器缺少能力或身份不符，保留限制，转到独立静态版。没有设计远程演示、共享链接、桌面端或生产托管。
- [插件选型、后续业务接入和验收计划](../../../docs/v2/02-dsh.md)
