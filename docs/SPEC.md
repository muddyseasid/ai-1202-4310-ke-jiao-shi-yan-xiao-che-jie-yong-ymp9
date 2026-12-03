# 科教实验小车借用接口与数据说明

科教器材课务员查询科教活动小车电量需求单时，使用 `POST /api/borrow-cart`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "找 小跑车",
  "facts": {
    "distance_km": 2.0,
    "reserve_percent": 12.0,
    "connector": "mag",
    "max_age": 240,
    "allow_floor": true
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/borrow-cart/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `distance_km` | 数值 | `2.0` |
| `reserve_percent` | 数值 | `12.0` |
| `connector` | 字符串 | `"mag"` |
| `max_age` | 整数 | `240` |
| `allow_floor` | 布尔 | `true` |

查询也接受 ` 接口=值`，可直接提供 `connector`。同一字段在两处给值时必须一致。

## 续查分页

课务员沿 `POST /api/borrow-cart` 连续翻找替补实验小车时，`limit` 即本页车位清单上限（1 至 20）。首页请求可带 `"continuation": true` 开启续查；响应在普通回执字段之外给出：

| 字段 | 含义 |
|---|---|
| `page` / `page_number` | 本页序号，从 1 开始 |
| `page_size` | 本页容量，等于本次 `limit` |
| `rows` | 仅本页可交付车位，结构与普通查询一致 |
| `has_more` / `exhausted` | 当前重算榜单是否还有未交合规车 |
| `cursor` / `next_cursor` | 下一页不透明游标；末页为 `null` |
| `session_id` | 续查台账编号，亦见于 `continuation.session_id` |
| `continuation.delivered_keys` | 同一需求累计已交的车位编号（含本页） |

后续页使用新的 `request` 幂等键并回传上一页 `cursor`（`page_token`、`next_cursor`、`continuation_token` 等字段名等价；也可调用 `POST /api/borrow-cart/continue` 或 `POST /api/continuation`）。游标只编码会话与已交页数，不冻结榜单：每一页都重新读取当前发布版词典/目录、请求时刻特征观测与授权，重新执行稀有词召回、秩融合与业务裁决；台账中的已交车位在召回前排除，因此跨页绝不重复，而中途掉电越界、停用、撤回的旧排位立即失效，刚充满、新发布或解除检修的合规车会进入下一页。同一页请求键或同一游标重试时回放原页，不重复登记。游标按身份与需求指纹（`query`、`facts`、`follows`）绑定；跨身份使用返回 `CONTINUATION_NOT_FOUND`，需求内容变化返回 `CONTINUATION_REQUIREMENT_CHANGED`，游标链失配返回 `CONTINUATION_CURSOR_STALE`，损坏游标返回 `INVALID_CURSOR`。调用方也可在首页用 `seen`/`seen_keys` 直接上报前页已交编号。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `charger_coverage` 展示本版业务目录。运行状态的 `traffic.cart_dispatch` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `稀有词匹配与查询覆盖` 文本检索和 `proximity` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
