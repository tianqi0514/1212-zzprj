# K01　技术标准补充检索与复验

**当前状态为待实测。** 工作台默认只查本项目的授权原文。已用回环 HTTP 替身验证请求、超时、撤权和降级，并用合成向量验证本地批量采集。没有连接真实 WeKnora，缺少获准的双人标注题集、同模型向量及三路实测记录。下文数字均为样本要求或验收线，不能作为实测成绩。

## 先验证本地路径

按[安装和启动说明](runbook.md)在仓库外建立独立环境。以下命令从仓库根目录执行，复用安装时的 `FEASI_V2_ENV`。测试只使用合成数据，不需要密钥。

```bash
(
  cd services/feasi-engine
  "$FEASI_V2_ENV/bin/python" -B -m unittest -v \
    v2_knowledge.test_recall v2_workspace.test_library v2_workspace.test_weknora \
    v2_workspace.test_knowledge_batch
  "$FEASI_V2_ENV/bin/python" -B -m v2_workspace.weknora
)
```

最后一条应返回 `state=pending` 和各组所需题数。[回环测试](../../services/feasi-engine/v2_workspace/test_weknora.py)中的问题和结果只测试格式与计分逻辑，不得转作验收题。先按[知识方案第 6 节](03-knowledge.md#6对照试验和退出条件)检查 K0 六类反例，再安排外部试验。

## 在获准的隔离项目启用

1. 为同一保密边界准备独立库和只读检索身份，先用获准的合成文本核对目标服务与 [v0.9.1 查询契约](03-knowledge.md#5weknora-v091-的接口和边界)。由有发布权限的人员在隔离环境另行上传、回读分块、逐项对齐本地锚点，验证替换和撤回。本应用只发单库查询，无自动建库、发布、同步或删除功能。未通过核验先保持关闭。
2. 在技术标准中核对已归档原件。用服务账号在仓库外的私有目录准备一份 JSON 清单。使用绝对路径、普通文件、权限 `0600`，禁止符号链接，最大 1 MiB。每个进程只使用一份清单，对应一个项目、一个工作修订和一个库。按下列结构替换占位符。可执行样例见回环测试的 `LoopbackTests.setUp`。

```json
{
  "tenant_id": "isolation-lab",
  "project_id": "<项目 ID>",
  "release_id": "<项目 revision 的十进制字符串>",
  "principals": ["<本地登录名>"],
  "kb_id": "<指定库 ID>",
  "policy_revision": "policy-1",
  "topics": [{
    "id": "heat",
    "kind": "standard",
    "query": "热源比选",
    "public_query": "热源方案比较",
    "bindings": [{
      "knowledge_id": "<文档 ID>",
      "chunk_id": "<分块 ID>",
      "content_sha256": "<返回 content 的 UTF-8 字节摘要>",
      "asset_ref": "<source_id>:<anchor_id>",
      "source_sha256": "<归档原件字节摘要>"
    }]
  }]
}
```

两份 SHA-256 均为 64 位小写十六进制。主题、库、远端文档和分块 ID 仅用英文字母、数字、下划线及连字符，长度 1–128。每主题最多 20 份文档。标准用 `standard`，获准的脱敏范例用 `report`。本地检索词去掉首尾空格后须在该类别中唯一匹配 `query`。只将已审通用词 `public_query`（最多 160 字）与限定文档 ID、召回参数发给指定库。不要把实际客户问题设成通用词。工作修订、原件、成员或策略变化后，须重新核对整份映射再原子替换文件。

3. 只在授权工作台服务进程的环境中注入下列值。由秘密管理器提供读取凭据，禁止写入前端、命令行、示例文件、日志或 Git。先完成依赖安装，再单独注入运行配置。

| 服务端变量 | 含义 |
| --- | --- |
| `FEASI_WEKNORA_ENABLED` | 仅 `1` 开启，未设置时关闭 |
| `FEASI_WEKNORA_ORIGIN` | 可信 HTTPS 源，仅协议、主机及可选端口。系统须信任证书 |
| `FEASI_WEKNORA_MANIFEST` | 上述清单的绝对路径 |
| `FEASI_WEKNORA_API_KEY` | 限单库、只读的检索密钥 |

4. 在同一隔离目录下使用 `bash scripts/workbench-v2.sh stop`，再由配置好的运行环境执行 `bash scripts/workbench-v2.sh start`。模型开关与知识检索独立。打开「技术标准」，依次查未配置词和已配置词。检查 `POST /v2/projects/{id}/library` 响应中的 `sidecar`。未启用、词未匹配或部分配置无效时为 `disabled`。有效查询为 `ok` 或 `empty`。仅看到本地命中不能证明外部连通。

本地结果优先，`candidate` 只提示待核线索。打开时再核对本地版本、原件和锚点。远端文本不授予正式引用资格。模拟停机、撤权、伪造分块与换版，检查不泄漏库外正文，且本地搜索、已核原件及复算仍可用。项目同时换版可能返回 409，应刷新重查。请求限时 800 ms，响应上限 256 KiB，不跟随重定向、不自动重试。连续五次传输失败或收到 401、403 后暂停 60 秒。

## 冻结题集、采集和离线复算

分开开发项目和验收项目。两名业务人员独立标注，先裁定分歧。冻结同一份预处理文本、授权快照、切分版本、题目、评分代码提交号和嵌入模型。第一轮关闭额外重排。将以下两个 UTF-8 JSON 文件保存在仓库外的受控目录，每份最多 32 MiB。

- `suite.json` 顶层含 `release`、`embedding`、`corpus_sha256`、`policy_sha256`、两名以上独立标注人代号数组 `reviewers`、题目数组 `cases`。每题写唯一 `id`、`group`、`question`、许可集合 `allowed`、正确集合 `expected`，另列必需依据 `required` 和允许正式引用的 `citable`。集合均为去重的 `source_id:anchor_id` 数组。必需和可引集合均须是正确集合的子集，正确集合不得超出授权。
- `observations.json` 顶层写入首轮校验返回的 `suite_sha256`，以及 `runs` 对象。其 `A`、`B`、`C` 三个数组各含每题一次实测。每项含题目 `id`、`status`、按实际顺序去重的 `ranked`、正式引用集合 `formal`、是否作肯定结论的布尔值 `affirmative`、请求毫秒数 `latency_ms` 和人工复核秒数 `manual_seconds`。状态填 `ok` 或 `empty`，反例还可如实填 `denied`、`scope_mismatch`、`stale_index`、`authorization_changed`、`invalid_response`。不可用和超时如实记录并保留原轮，不能改填空返回。

| 分组 | 数量 | 标注要求 |
| --- | ---: | --- |
| `exact` | 40 | 精确条号与定额，至少一个正确锚点 |
| `semantic` | 60 | 口语、同义词和跨章查找，至少一个正确锚点 |
| `unanswerable` | 20 | 无适用答案，正确集合为空 |
| `negative` | 30 | 正确集合为空，逐题标注 `threat`，覆盖 `cross_scope`、`revoked`、`stale`、`forged` |

A 路用本地检索，B 路在 A 上增加本地向量候选，C 路在 A 上增加获准的 WeKnora 候选。保持同一权限、筛选及语料，记录实际走过的通道和逐题差异。将 `K01_DIR` 设为受控目录绝对路径。离线命令只访问指定文件，无需账号或密钥。

### 批量采集

1. 按[合成输入结构](../../services/feasi-engine/v2_workspace/test_knowledge_batch.py)准备 `corpus.json` 与 `policy.json`，两份顶层 `release` 均与题集一致。语料按界面原件顺序在 `documents` 中保留 `source_id`、`kind`、`name`、`edition`、`anchors`。每个锚点含 `id`、`label`、`text`、`text_sha256`，需人工读取的保留 `manual=true`。仅导出许可的脱敏范围，不拷贝工作库。权限文件中的 `grants` 按题目 ID 保存 `kind`、获准的原件 ID 数组 `sources` 及是否启用补充候选的布尔值 `augment`。精确条号或已知定额直查时设为 `false`。权限须从冻结策略独立取得，禁止根据预期答案反推。
2. 先跑下方第一条，将两个摘要写入题集，再跑第二条取得 `suite_sha256`。用同一嵌入模型预计算向量。`vectors.json` 顶层放 `suite_sha256` 和 `embedding`，`anchors` 将全部可机读非空锚点的 `source_id:anchor_id` 映射到向量，`questions` 将启用补充候选且有许可原件的题目 ID 映射到已审主题的向量。向量须非零、等维，维度不超过 8192。
3. C 路仅导入已获准的实测。`replies.json` 含相同 `suite_sha256` 和各题的 `rows`。每条保留题目 `id`、实测 `latency_ms`、项目库返回的 `sidecar` 和第一页 `results`。结果只保存 `source_id` 与 `anchor_id`，不保存原文或请求头。保持项目全部范围、不额外筛选。须启用补充候选的题目若仅走本地，保留实际降级状态。
4. 第三条批量采集。缺向量或 C 路数据时省略相应的 `--vectors` 或 `--replies`，仅得到已有通道。输出仅限当前用户，已有文件会拒绝覆盖。复核人另存为 `observations.json`，逐条据实填写 `formal`、`affirmative`、`manual_seconds` 三个空值。最后一条复算。

```bash
(
  cd services/feasi-engine
  "$FEASI_V2_ENV/bin/python" -B -m v2_workspace.knowledge_batch \
    --corpus "$K01_DIR/corpus.json" --policy "$K01_DIR/policy.json"
  "$FEASI_V2_ENV/bin/python" -B -m v2_workspace.weknora --suite "$K01_DIR/suite.json"
  "$FEASI_V2_ENV/bin/python" -B -m v2_workspace.knowledge_batch \
    --corpus "$K01_DIR/corpus.json" --policy "$K01_DIR/policy.json" --suite "$K01_DIR/suite.json" \
    --vectors "$K01_DIR/vectors.json" --replies "$K01_DIR/replies.json" --output "$K01_DIR/raw.json"
  "$FEASI_V2_ENV/bin/python" -B -m v2_workspace.weknora --suite "$K01_DIR/suite.json" \
    --observations "$K01_DIR/observations.json"
)
```

采集器在内存中复用本地原文匹配与锚点摘要校验。B 路先限定当题授权原件，再取余弦相似度为正的前五个锚点，按工作台顺序合并去重。本地精确命中在前。A、B 记录查询用时，不含向量生成、鉴权或网络。C 保留实际返回顺序和耗时。禁止用这组时间替代同机端到端测速。

**判读。** 输入无效时退出码为 2。缺实测、超时或通道不可用时保持 `pending`，不得删题、改分母或报告增益。仅 `scored` 提供质量汇总。前三个锚点命中任一正确项计一题。C 须保留 A 所有精确命中，语义组较 A 至少提高 10 个百分点且比 B 至少多命中 3 题。各路越权、错误正式引用、无答案肯定结论均须为零。另核必需依据覆盖、范例结构可用率和人工工时。

**运行复验。** 同机同并发，冷暖分开，各跑 3 轮，每路每轮至少 300 次。一次可用顶层 `latency_trials_ms` 的 `A`、`B`、`C` 三个毫秒数组复算一轮 P95。热查询目标 ≤ 600 ms，超时率 < 1%。另存每轮超时、峰值内存、索引耗时、人工节省与实际月增量成本。保存提交号、输入摘要、预期与实际、逐题差异、阻塞原因及复跑命令。质量与时延字段不能独立决定上线。

## 撤销与升级

发现越权、错引或异常成本时，立即撤下对应私有清单并吊销远端访问。停服，移除上述运行配置，以关闭状态重启。重查相同问题，核对 `sidecar=disabled`、本地结果与 A 一致、无新外发、既有原件可定位。交由索引维护人清理授权副本、缓存和待同步任务，确认删除完成且旧版本不可再检索，保留本地底账和审计记录。升级服务、模型或切分规则时先保留旧版本及清单摘要，在独立库重新跑 K1–K3，未经核对不得复用旧映射。
