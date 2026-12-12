# 推演写作 2.0 · 服务器部署与核验

## 用户入口

登录内网 DeepSeek Harness，在左侧「推演写作」下方点击同级的「推演写作 2.0」。如果仍显示旧版菜单，保存手头工作后刷新。右侧进入「我的项目」，点击「新建项目」。服务器首次使用为空库，未导入任何旧项目或本机测试账号。[咨询师指南](consultant-guide.md)的空项目章节可直接使用。

沿用 DSH 登录和报告写作权限。首次打开时建立仅供身份关联的 2.0 用户记录，不设置独立密码。成员需要先进入一次 2.0，再由项目负责人按 DSH 用户名分配角色。DSH 管理员不会自动取得别人的项目或审批资格。退出使用宿主的账号菜单。

## 目录与边界

相对于现有 DSH 安装根目录 `$BASE`。

| 项目 | 现有 | 新增 |
|---|---|---|
| 侧栏 | 推演写作，排序 5 | 推演写作 2.0，排序 6 |
| 插件 | `plugins/dsh-plugin-feasi-archive` | `plugins/dsh-plugin-feasi-workbench` |
| 后端 | `services/feasi-engine` | `services/feasi-workbench-v2` |
| 服务入口 | 保留原路由 | `/writing-v2/`，请求前缀 `/writing-v2/v2/` |
| 数据 | 不迁移 | systemd 管理的 `/var/lib/feasi-workbench-v2`，权限 0700 |

[宿主插件](../../plugins/dsh-plugin-feasi-workbench/dsh/server.js)在每个请求核对来源、会话和 `module.write` 权限。代理仅允许工作台页面和指定业务路径。使用单独的 [Unix 服务](../../services/feasi-engine/v2_workspace/dsh_server.py)，不开放新 TCP 端口。宿主进程需要有权连接 `/run/feasi-workbench-v2/service.sock`，该文件权限为 0600。后端忽略浏览器 Cookie，仅信任私有套接字上的宿主身份，并再次检查项目成员、版本、授权。服务不提供独立登录和首账号注册，不能与本机账号库混用。

本次宿主为内网 HTTP，传输未加密。浏览器使用 `getRandomValues` 生成标识，用锁定版本的 `@noble/hashes` 验证下载文件的 SHA-256。涉及敏感文件前需按现场要求配置受信 HTTPS，切换域名或协议时使用新来源重打插件包。此单元默认不启用外部模型与 WeKnora，正文、原件、本地查询、试算与出件可独立工作。

## 复现安装

已实测 DSH 0.2.3-alpha.4、认证插件 0.2.1、旧插件 0.5.0，服务器 Node 22.23.4、pnpm 11.28.5、Python 3.12.3、SQLite 3.45.1 与 Pillow 12.3.0。PDF、扫描件处理依赖 Poppler、Tesseract 中英文、中文字体和 LibreOffice。指定 `DSH_ORIGIN` 为浏览器实际协议和主机端口，不含路径或尾斜杠。以下打包命令在仓库根执行。

```bash
(cd plugins/dsh-plugin-feasi-workbench && npm ci --ignore-scripts)
out="$(mktemp -d)"
bash scripts/dsh-v2/package.sh "$DSH_ORIGIN" "$out"
```

通过获准连接传送 `$out/feasi-v2.tar.gz`，按打包输出核对摘要后在服务器私有暂存目录解压，执行 `sha256sum -c sha256.txt`。该包只包含 2.0 服务代码、行业包、模板单元、静态构建和配置了服务器模式的插件。直接在 `dsh/` 执行 `npm pack` 会保留开发预览配置。

1. 确认 `$BASE` 指向现有 DSH 根目录。首次安装须确保新增目录、数据目录和服务名未被占用。把解压后两个新增目录按原层级复制过去。保留宿主与旧版目录。源码和前端允许服务用户读取，由管理员写入。用 `python3 -m venv "$BASE/services/feasi-workbench-v2/.venv"` 建立专用环境，用该环境的 Python 安装 `Pillow==12.3.0`。现场用校验过的 Linux wheel 离线安装。
2. 将 `feasi-workbench-v2.service.in` 中的 `@BASE@` 换为实际绝对根目录，保持原有层级，使用 `systemd-analyze verify` 核查。安装到 `/etc/systemd/system/feasi-workbench-v2.service`，执行 `systemctl daemon-reload` 和 `systemctl start feasi-workbench-v2`。确认服务及套接字权限。使用 `curl --unix-socket /run/feasi-workbench-v2/service.sock -H 'X-Feasi-Actor: health' http://localhost/v2/health` 检查健康状态，此路径不会建号。
3. 备份完整的 `$BASE/dsh-home/profiles/web`。在隔离 `DSH_HOME` 的同路径放一份副本，先运行下方插件安装命令，再运行 `./node_modules/.bin/dsh --profile web --dump-config`。配置输出可能涉及敏感信息，只供管理员在受控目录核查。确认旧插件与认证插件完整不变。
4. 保存当前会话工作，核实宿主启动脚本、进程号和端口，选择允许短暂重连的时段。仅停止目标 DSH Web，显式将 `DSH_HOME` 切回原目录，再运行安装命令。按原配置启动 Web，核实旧版、新版和未登录访问限制，再执行 `systemctl enable feasi-workbench-v2`。此项只控制 2.0 后端自启，DSH Web 延续原有管理方式。

```bash
cd "$BASE/dsh-runtime"
./node_modules/.bin/dsh plugin --profile web add \
  "file:$BASE/plugins/dsh-plugin-feasi-workbench/dsh-plugin-feasi-workbench-2.0.0.tgz"
```

## 复验和回退

- `systemctl is-active feasi-workbench-v2` 应为 active。未登录访问 `/writing-v2/v2/session` 应返回 401。用已登录的 Chrome 在两个入口间切换，检查新版可打开建项表单，旧版能进入资产归档。不得在客户项目中试写。
- 构建后在插件的 `dsh/` 目录运行 `npm test`、`npm run test:preview` 与 `node test/mounted.mjs`。最后一项仅模拟宿主身份与外壳，使用真实 Node 代理、Unix 服务、Chrome 与临时 SQLite，覆盖上传、保存、确认、下载和换人隔离。
- Linux 服务器可将仓库中的 [verify.py](../../scripts/dsh-v2/verify.py) 作为标准输入，在安装目录 `services/feasi-workbench-v2` 运行 `.venv/bin/python -B -`。用隔离系统用户及临时目录执行，测试 36 → 48 班、未批正式稿阻断、审阅稿和 PDF。脚本自建套接字、数据库与原件，退出自动清理。
- 新入口故障时先停止宿主 Web，保留当前 web profile 供核查。无后续管理变更时可恢复本次保存的完整 profile。若有后续变更，先在副本验证仅移除该包，保护其他插件。按原方式启动 Web，核对旧版健康和登录。停用 2.0 执行 `systemctl disable --now feasi-workbench-v2`，不要删除数据目录。升级前停写并加密备份完整状态目录，保持程序、数据库及原件的版本一致。
