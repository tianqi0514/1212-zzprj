# v2_knowledge　可选检索适配器

[检索决策与试点设计](../../../docs/v2/03-knowledge.md) ｜ [上游 v0.9.1 单库混合查询](https://github.com/Tencent/WeKnora/blob/v0.9.1/website-docs/04-api/02-api-knowledge.md#L221-L252)

这是独立的离线参考实现。它不会打开现有项目数据库、联网、保存密钥或调用模型。现有工作台尚未加载它。

## 本地运行

在仓库根目录执行，测试仅使用 Python 标准库和合成数据。

```bash
cd services/feasi-engine
python3.11 -B -m unittest v2_knowledge.test_recall -v
```

[测试](test_recall.py) 内含完整的请求与回包示例，以及一个内存 SQLite 撤权案例。合成授权表仅存在于测试内存中。

## 宿主接入约定

```python
from v2_knowledge import Scope, recall

def suggestions(session, project, release, topic_id, resolve, transport=None):
    # 身份与版本先由宿主核准。外部输入只选择预审主题。
    scope = Scope(session.tenant_id, project.id, session.user_id, release.id)
    return recall(scope, topic_id, resolve=resolve, transport=transport)
```

- `resolve(scope, query_id)` 在发出请求前及命中后重查本地权限和当前有效版本，按稳定顺序返回不可变的 `Grant`。无权限返回 `None`。主题通过受控词表映射到通用查询语句。禁止把原始用户输入、模型提供的范围或缓存的旧清单转发给检索服务。
- `Binding` 绑定远端文档 ID、分块 ID、回读分块内容的 UTF-8 SHA-256、本地不可变资产锚点和原件完整 SHA-256。一个命中只能回指一个明确的本地锚点。只有仍有效、未撤权、已核对映射的条目可进入授权清单。
- `transport.post(path, payload, *, timeout_s)` 由宿主实现，返回 HTTP 状态码和响应体字节串。必须绑定一个经审批的 HTTPS 服务地址和对应库的受限读取身份。由宿主执行证书校验、禁用重定向、连接与读取的整体截止时间、流式解压后的大小上限和日志脱敏。参考实现请求 800 ms 截止，接收后再次检查 256 KiB 上限。它无法强行中止忽略超时的传输函数。
- 默认不传输。一次只查一库，最多 20 份已授权文档，最多返回 10 项。超范围整体拒绝。以上是本试验的预算，不代表上游服务限制。
- `Result.status == "ok"` 时只含去重的本地候选标识与摘要，`Candidate.citable` 固定为假。后续须在本地重新授权、打开原件、核对版本与适用性，再经过独立的证据签发流程。不得把此标记当作服务端授权机制。
- `empty` 表示旁路未命中。其余状态均无旁路候选，保留已有本地结果。出现 `denied`、`scope_mismatch`、`authorization_changed` 或 `stale_index` 时记录受控审计事件，排查权限或版本。不要用更宽的凭据自动重试。

## 仍需实测

在隔离环境验证自有脱敏文档切分后，`GET /chunks/{knowledge_id}` 读出的文本与 `hybrid-search` 返回文本能否精确匹配，包括中文标点、换行、表格和父子分块。无法映射时拒绝该批请求，修复发布流程后再评估。代码没有实现上传、删除、真实传输、权限持久化、正式引用、索引融合或自动熔断。
