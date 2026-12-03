# 科教实验小车借用业务模块与运行约束

领域 AI/ML · 搜索与推荐

## 功能模块

| 序号 | 模块 | 职责 | 实现 | 测试 |
|---|---|---|---|---|
| M1 | 来源登记 | 按来源编号和修订号记录提交，隔离格式异常及同版冲突。 | `src/cartcharge/cart_checkin/service.py`、`src/cartcharge/cart_checkin/manifest.py` | `tests/test_intake.py` |
| M2 | 在线发布 | 事务提交当前索引、词典与授权指纹。撤回与收紧授权跨回滚保留。 | `src/cartcharge/battery_schemas/service.py`、`src/cartcharge/battery_schemas/reconcile.py` | `tests/test_edition.py` |
| M3 | 查询理解 | 按生效窗口解读词典，以原文字符区间提供改写证据。 | `src/cartcharge/trip_requirements/service.py`、`src/cartcharge/trip_requirements/rewrite.py` | `tests/test_query.py` |
| M4 | 多路检索 | 先检验可见范围，再融合文本倒排与第二条检索路径。 | `src/cartcharge/cart_neighbors/service.py`、`src/cartcharge/cart_neighbors/postings.py` | `tests/test_recall.py` |
| M5 | 业务裁决 | 把候选裁决为可接受或排除，记录业务依据和必要的数值。 | `src/cartcharge/charge_estimation/service.py`、`src/cartcharge/charge_estimation/estimation_rules.py` | `tests/test_policy.py` |
| M6 | 线上事件 | 把停用、授权、观测和预约事件绑定在对象修订与生效时刻上。 | `src/cartcharge/battery_readings/service.py`、`src/cartcharge/battery_readings/fold.py` | `tests/test_events.py` |
| M7 | 响应记录 | 记载查询序号与裁决，产生可对账的结果及操作证据。 | `src/cartcharge/checkout_slip/service.py`、`src/cartcharge/checkout_slip/present.py` | `tests/test_receipt.py` |
| M8 | 续查分页 | 沿原借车接口逐页翻找替补小车：每页按当前词典、目录与线上事件重新召回排位，续查台账记住本需求已交车位编号，跨页去重、重试不重推，新合规车即时可见、失效排位立即重算。 | `src/cartcharge/continuation/`、`src/cartcharge/desk.py` | `tests/test_continuation.py` |

## 运行约束与回归验证

| 编号 | 边界情形 | 处理 | 实现 | 测试 |
|---|---|---|---|---|
| TRAP-14 | 来源键和修订号一致但内容冲突 | 这组记录隔离并保留行号 | `src/cartcharge/cart_checkin/manifest.py` | `tests/test_intake.py::TestIntake::test_conflicting_source_revision` |
| TRAP-23 | 服务到期时刻重复计算 | 按半开区间剔除已过期记录 | `src/cartcharge/cart_neighbors/contracts.py` | `tests/test_recall.py::TestRecall::test_expiry_is_half_open` |
| TRAP-26 | 两次发布争用在线版号 | 比较当前版号后拒绝过期提交 | `src/cartcharge/battery_schemas/service.py` | `tests/test_edition.py::TestEdition::test_stale_release_rejected` |
| TRAP-35 | 当前用户整批候选均被屏蔽 | 安全返回空结果和有效计数 | `src/cartcharge/cart_neighbors/service.py` | `tests/test_recall.py::TestRecall::test_all_masked_returns_empty` |
| TRAP-42 | 较新的观测值提前进入历史请求 | 仍以请求时间过滤特征事件 | `src/cartcharge/battery_readings/fold.py` | `tests/test_events.py::TestLiveSignals::test_future_reading_cannot_reach_earlier_lookup` |
| TRAP-43 | 没有正向检索证据 | 返回证据不足，覆盖率为零 | `src/cartcharge/checkout_slip/present.py` | `tests/test_receipt.py::TestReceipt::test_empty_result_has_zero_coverage_and_a_named_outcome` |
| TRAP-45 | 兼容字符改变归一化长度 | 改写位置可回到原文字符区间 | `src/cartcharge/trip_requirements/contracts.py` | `tests/test_query.py::TestQuery::test_original_offsets_survive_unicode_expansion` |
| TRAP-50 | 两条召回路径分数级差过大 | 采用秩融合，缩放后排序一致 | `src/cartcharge/cart_neighbors/postings.py` | `tests/test_recall.py::TestRecall::test_rank_fusion_is_invariant_under_channel_scaling` |
| TRAP-53 | 同批次其余请求有不同长度 | 按请求独立构造和裁决候选 | `src/cartcharge/checkout_slip/service.py` | `tests/test_receipt.py::TestReceipt::test_mixed_batch_matches_single_request` |
| TRAP-54 | 词典更新时旧检索条目被复用 | 联动更新各阶段版本与输入指纹 | `src/cartcharge/battery_schemas/service.py` | `tests/test_receipt.py::TestReceipt::test_revision_invalidates_every_stage_and_returns_from_new_process` |
| TRAP-55 | 续查锁定初页快照，掉电不达标的旧车仍被推给课堂 | 每页重新读取当前版目录与事件并完整重算召回、融合与裁决，游标只指向会话与页码 | `src/cartcharge/continuation/service.py` | `tests/test_continuation.py::TestContinuation::test_power_loss_and_deactivation_invalidate_old_rank_immediately` |
| TRAP-56 | 动态换榜用偏移翻页会跳过刚充满上线的新车 | 新合规车参与当页重排，已交编号从召回集合排除后按页取量 | `src/cartcharge/continuation/service.py` | `tests/test_continuation.py::TestContinuation::test_newly_charged_published_and_resumed_carts_are_visible_in_time` |
| TRAP-57 | 同一需求重试续查时前页车位编号重复露面 | 续查台账按身份与需求指纹保存已交编号，同页请求键/游标重试直接回放本页 | `src/cartcharge/continuation/service.py` | `tests/test_continuation.py::TestContinuation::test_retrying_a_page_replays_it_and_keeps_prior_numbers_absent` |
| TRAP-58 | 中途掉电越界或停用后旧排位继续进入召回排位 | 失效记录在当前页的可见范围/业务裁决中被剔除，旧游标不携带任何名次 | `src/cartcharge/cart_neighbors/service.py`、`src/cartcharge/continuation/contracts.py` | `tests/test_continuation.py::TestContinuation::test_pages_partition_the_live_ranking_without_repeat` |

变动的完整示例在 `sample_data/cart-checkin.json`。依次执行登记、发布、正常查询、线上事件、退化查询、增量发布及回滚，由 `demo` 在独立台账重放。

## 续查分页协议（M8）

`POST /api/borrow-cart` 的请求体在普通查询契约之外接受续查控制字段：首页可带 `"continuation": true`（或任意游标/会话字段、`page`、`page_size`、`seen`），`limit` 即每页车位数（1–20）。响应在原回执之外增加 `page`、`page_number`、`page_size`、`has_more`、`cursor`/`next_cursor`（下一页不透明游标，末页为 `null`）、`session_id` 与 `continuation` 台账块（含累计 `delivered_keys`）。后续页原样回传 `cursor` 并使用新的 `request` 幂等键；专用路由 `POST /api/borrow-cart/continue`、`/api/continuation` 等价。游标绑定身份与需求指纹（查询、事实、`follows`），跨身份或改需求返回 `CONTINUATION_NOT_FOUND`/`CONTINUATION_REQUIREMENT_CHANGED`；同页重试幂等回放。续查不保存榜单快照：每页都按当前发布版号、请求时刻特征与较晚核验的授权重算，已交车位在召回前排除，因此掉电、停用、撤回、新发布、充满或解除检修都在下一页即时生效。
