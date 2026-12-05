# 六服务可观测性验收 · 2026-11-06

六个独立 Spring Boot 服务通过业务回归，并分别向 Prometheus 导出指标、向 Jaeger 导出真实 HTTP Span。完整取值、每条 Trace 的父子 Span ID、匹配的 JSON 日志和停机缺失标记保存在[脱敏验收数据](observability-2026-11-06.evidence.json)。

## 业务回归

- JDK 21，六 Schema 的隔离 MySQL 8.0.44。`mvnw.cmd -B -ntp verify` 退出 0，共 109 项，0 失败、0 错误、0 跳过。共享库 19 项，User 10、Product 5、Inventory 22、Cart 19、Order 20、Payment 14。其中 30 项实际连接 MySQL。
- 六 JVM 业务烟测退出 0，22 组断言、401 次真实 HTTP 请求，默认时区 Asia/Shanghai。覆盖登录、购物车、下单、付款、库存确认、失败释放、响应丢失对账、服务重启及独立启动。该套件额外匹配到 524 行请求关联日志。Jaeger 的父子调用证据取自下方单独的 Agent 验收。

## 六个 Prometheus 目标

前六个数值列来自原生检测端同一时刻的快照（07:11:37 UTC）；最后一列来自隔离 Compose 数据库暂停试验。HTTP 指标来自业务路由，P95 由实际桶估算。CPU 和 JVM 列分别为进程 CPU 占比、堆已用/堆上限比例。这是低流量验收样本，不用于比较服务性能。

| service.name | QPS | 基线 5xx 比例 | 平均 ms | P95 ms | CPU | JVM 堆 | Compose 故障期 5xx/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| user-service | 0.0622 | 0% | 39.35 | 240.11 | 0.23% | 46.37% | 0.01893 |
| product-service | 0.0482 | 0% | 5.15 | 6.78 | 0.26% | 40.85% | 0.01056 |
| inventory-service | 0.0528 | 0% | 5.44 | 8.17 | 0.20% | 52.17% | 0.01145 |
| cart-service | 0.0607 | 0% | 10.17 | 145.73 | 0.39% | 38.70% | 0.01076 |
| order-service | 0.0578 | 0% | 10.06 | 13.56 | 0.42% | 46.87% | 0.01200 |
| payment-service | 0.0557 | 0% | 6.22 | 9.44 | 0.20% | 39.60% | 0.01277 |

原生验收缩短抓取和求值间隔至 3 秒，沿用 Compose 的同一组记录规则和 2 分钟窗口。逐服务检查了实际 histogram bucket、业务指标中无 Actuator 路径、各序列标签中无指定业务 ID/traceId 标签名或本轮用户/商品/订单 ID 值。Compose 验收用配置中的 15 秒间隔。

## Trace 与日志

验收客户端不发送 traceparent。先按真实 HTTP 请求的 requestId 找到 JSON 日志，再用日志里的 traceId 读取 Jaeger v3 Trace。每条调用边都核对同一 Trace 中下游 SERVER 的 parentSpanId 与上游 CLIENT 的 spanId 相等，并比对下游请求日志的路由、service 与 traceId。

| 入口 | Agent 产生的 traceId | 实测 Span 数 | 核验到的调用 |
|---|---|---:|---|
| 登录 | `2185d3f93dc9fd09d63d9689e7e45cd6` | 4 | User 登录，独立根请求 |
| 加购 | `953dfd0ab386d18d25ff07e922be405c` | 47 | Cart → Product 校验 |
| 创建订单 | `4e4308291875810d0475d944df651873` | 194 | Order → User 状态、Cart 快照、Product 定价、Inventory 预留 |
| 支付 | `11a2bd541fb6a368ccf97ad7fe2d692e` | 287 | Order → Payment 付款、Inventory 确认 |

例如，加购时 Cart 的 CLIENT Span 为 `a87518fa2280ba2f`，Product 的 SERVER Span 为 `6a45f85bfe8b9fe6`，后者的父 ID 就是前者。商品服务记录了同一 traceId 和路由模板 `/internal/products/batch-validate`。原生启动脚本的 `-JavaAgent` 入口也用 Product 的真实 `GET /api/products` 独立复核。

## 服务停用与数据库故障

- **原生 Product 完全停止。** 07:11:40 UTC，Product 的 `up=0`，其余五个均为 1，只有 Product 的不可用告警触发。检测端仍返回 Product 记录，availability 为 0，七项业务指标为 null 且标记缺失。依赖它的 Cart 实际返回 503，抓到 0.03087 次 5xx/秒，5xx 比例为 21.58%。Product 在 07:11:58 UTC 恢复，告警解除。
- **Compose Cart 容器完全停止。** 07:10:25 UTC，Cart 的 `up=0`、其余五个为 1，六个受检特征退出查询，告警仅定位 Cart。07:10:54 UTC 重启后六个目标均为 1，告警解除。
- **专用 Compose MySQL 暂停 27 秒。** 两批各六个只读业务请求全部返回 503；六服务都产生了正的 5xx 率，数据库恢复后回到原 HTTP 状态，六个目标可抓取。库存/支付使用随机不存在的 ID，基线与恢复状态均为预期的 404。实验限于专用项目，设置独立恢复看门狗，没有 HTTP 故障控制入口。

## 配置与复核

Compose 包含六个独立业务容器、MySQL、Prometheus、Jaeger；本机 UI 与业务调试端口只发布到回环地址，Payment、MySQL 和 OTLP 在容器网络内。每个容器运行各自的 JAR、连接各自 Schema，JWT 私钥仅挂载给 User。实际镜像 digest、Agent 哈希、端口覆盖变量和启动命令见[本地观测栈说明](../../infrastructure/README.md)。六服务观测的业务 API、数据表和 Flyway 迁移均未修改。

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
# 将隔离测试库配置映射为 *_IT_DB_* 和 ORDER_MIGRATION_*，再执行完整回归。
.\mvnw.cmd -B -ntp verify
python -u scripts/smoke-six-services.py --env-file .local/phase2-lab/.env --jar-root .local/phase2-build --jvm-timezone Asia/Shanghai

# 一个终端运行本机 Jaeger，另一个运行烟测。工具版本/下载哈希见本地观测栈说明。
.local/phase2-tools/jaeger-2.23.0-windows-amd64/jaeger.exe --config infrastructure/jaeger/config.yml
python -u scripts/smoke-observability.py --env-file .local/phase2-lab/.env --jar-root .local/phase2-build --agent .local/observability-tools/opentelemetry-javaagent-2.33.1.jar --prometheus .local/observability-tools/prometheus-3.13.3.windows-amd64/prometheus.exe --check-outage

python infrastructure/provision.py
$env:OBS_JAR_ROOT='.local/phase2-build'
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env config --quiet
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env up --build -d
python infrastructure/check-compose.py --pause-test-db-only
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env stop
```

`.local/phase2-lab/.env` 是本轮另起的回环 MySQL 实例的私有六库配置；复跑时替换为自己的独立测试环境。日常可直接使用正常 Maven 输出并省略 `--jar-root` 和 `OBS_JAR_ROOT`。若同时运行原生/Compose Jaeger，请为 Compose 指定空闲的 `JAEGER_UI_HOST_PORT`。所有私有凭据、大日志及 TSDB 留在 ignored 目录。

初轮业务烟测与构建共用了被运行中 Order JVM 占用的目标 JAR，重打包后 Order 重启失败。改用独立构建目录重包，并完成根目录全量 verify 和上述两套实跑。告警仅表示对应 Prometheus 目标抓取失败。此次未验收日志消费端跨轮转/重启的去重、检测模型、监控 UI 或生产部署。
