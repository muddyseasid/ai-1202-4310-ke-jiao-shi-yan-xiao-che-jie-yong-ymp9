> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 科教实验小车借用

科教器材课务员处理科教活动小车电量需求单，服务给出按当前电池特征与保底里程核验的租借车位。适用记录、词典及运营事件存放在本地 SQLite 文件中。查询响应包含对象修订号与处置原因。

## 运行与核对

```bash
PYTHONPATH=src python3 -m cartcharge demo
python3 -m unittest
```

`demo` 使用临时台账，输出 `normal`、`degraded`、`updated` 与 `restored` 四个阶段。`initial_import.quarantine` 给出异常行号。`versions` 对应本次使用的词典、索引和业务裁决版号。`business_result` 是科教器材课务员需要读取的结果。

## 常用命令

```bash
PYTHONPATH=src python3 -m cartcharge bootstrap
PYTHONPATH=src python3 -m cartcharge status
```

`bootstrap` 把随附数据写入空台账。`borrow-cart --input 文件` 读取一条 JSON 查询，`import`、`publish`、`rollback`、`signal` 接受同样的输入方式。`--input -` 从标准输入读取。请求结构见 [接口与数据说明](docs/SPEC.md)。

需要连续翻找替补小车时，在同一借车请求中带 `"continuation": true`（或首页给 `page`/`seen`），响应的 `cursor` 指向下一页；后续页把 `cursor` 原样回传并使用新的 `request` 键，也可使用 `continue-cart --input 文件` 或 `POST /api/borrow-cart/continue`。续查每页实时重算榜单并按台账去重，已交车位不重复、掉电/停用车辆即时剔除、新合规车及时可见，详见 [docs/DEPTH.md](docs/DEPTH.md) 的 M8 与 [docs/SPEC.md](docs/SPEC.md) 的「续查分页」。

## 启动服务

```bash
docker compose up -d --build
docker compose exec -T app python3 -m cartcharge bootstrap
curl -fsS http://127.0.0.1:18209/healthz
curl -fsS http://127.0.0.1:18209/routes
```

本机可执行 `PYTHONPATH=src python3 -m cartcharge serve`。HTTP 维护端点使用环境变量 `SERVICE_OPERATOR_TOKEN`，其他已配置身份使用各自的令牌。示例查询存于 `sample_data/cart-checkin.json` 的 `normal` 字段。测试可用 Python 3.11 自带的 `unittest`，已有 pytest 的环境也可直接执行 `pytest -q`。
