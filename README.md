# 可研报告推演写作工作台（Feasibility Workbench）

**1212-codex · 推演写作 2.0 · 方案 C 四视图**　[整体设计与技术选型](docs/v2/README.md) · [运行合成案例](plugins/dsh-plugin-feasi-workbench/README.md) · [试点与验收](docs/v2/07-acceptance.md)。下文为 v0.5 基线说明。

基于 **DeepSeek Harness (`@deepseek-ai/dsh`)** 零源码 Fork 构建的政府投资项目可行性研究报告推演写作系统，包含企业级登录权限插件、全栈归档推演应用插件、独立 Python 知识单元抽取引擎、运维脚本及完整设计文档。

## 目录结构

```text
.
├── services/feasi-engine/           # Python 知识抽取与归档内核（DocIR / 知识单元抽取 / 硬校验 / 变量字典 / 下游查询 API / 金标准评测集）
│   ├── packs/                       # 行业大纲与专业包配置（outline-gov304 / pack-edu / pack-research）
│   ├── eval/                        # 金标准标注集（eval/gold）与评测脚本/报告（eval/run_eval.py）
│   └── tests/                       # 单元测试与回归测试套件
├── plugins/
│   ├── dsh-plugin-feasi-auth/       # 零 Fork 企业级登录与 RBAC 权限插件（scrypt 哈希 + HTTP/WS 鉴权）
│   └── dsh-plugin-feasi-archive/    # 官方全栈应用插件（Host RPC / Range 文件流 / 3 个 DSH 只读工具 + React 19 UI）
├── scripts/                         # 服务端启停与平滑升级脚本（start/stop/status/upgrade-dsh.sh、start/stop-engine.sh）
├── docs/                            # 系统总体架构、模块一/模块二设计、抽取器评估与优化方案等设计文档
├── prototype/                       # 高保真交互原型（HTML）
└── 项目备忘录.md                      # 项目全局上下文、技术路线与阶段里程碑（已脱敏）
```

> 注：客户原始标准 PDF 与历史可研 `.docx` 样本目录（`可研标准规范依据/`、`学校类-可研/`）及运行期数据（`workspace/`、`dsh-home/`、`*.db`、密钥凭证等）均已在 `.gitignore` 中排除，不纳入代码仓库。

## 密钥与凭证配置（安全说明）

本仓库**不包含任何真实 API Key、服务器密码或用户凭据**。部署或本地测试时，请通过以下方式安全注入：

1. **DSH 凭证文件**（推荐，权限 `600`）：在 `$DSH_HOME/.credentials.yaml` 中配置：
   ```yaml
   version: 1
   refs:
     DEEPSEEK_API_KEY: "<YOUR_DEEPSEEK_API_KEY>"
     LOCAL_QWEN_VL_API_KEY: "<LOCAL_QWEN_VL_API_KEY>"
     LOCAL_QWEN38_API_KEY: "<LOCAL_QWEN38_API_KEY>"
   ```
2. **环境变量**：亦可直接导出 `DEEPSEEK_API_KEY`、`LOCAL_QWEN_VL_API_KEY`、`LOCAL_QWEN38_API_KEY`。
3. **管理后台**：使用管理员账号登录后，在左下角「设置 → 模型配置」中维护各模型接口地址与密钥（后端存储与接口返回均自动脱敏）。

## 运行测试

```bash
cd services/feasi-engine
python3 -m unittest discover -s tests -p "test_ku_*.py" -v
python3 -m unittest tests/test_models_and_extractors.py tests/test_file_range_and_ai_queue.py -v
```

评测金标准用法详见 [services/feasi-engine/eval/README.md](services/feasi-engine/eval/README.md)。

## 零 Fork 插件更新流程

```bash
# 1. 打包插件（需先递增 package.json 版本号）
cd plugins/dsh-plugin-feasi-archive && npm pack

# 2. 通过 DSH CLI 安装到本地 runtime 并重启
cd /data/tianqi-1209-写作/dsh-runtime
./node_modules/.bin/dsh plugin --profile web add file:/path/to/dsh-plugin-feasi-archive-<ver>.tgz
/data/tianqi-1209-写作/scripts/stop-dsh.sh && /data/tianqi-1209-写作/scripts/start-dsh.sh
```
