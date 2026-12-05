# 本地六服务观测栈

六个业务容器分别运行自己的 Spring Boot JAR，使用 MySQL 独立 Schema 和各自的 app/migrate 账号。Compose 项目使用自己的数据卷及凭据。Prometheus 通过容器名抓取六个 `/actuator/prometheus`，Java Agent 通过内部 OTLP/HTTP 4318 发送到 Jaeger。MySQL、Payment 和 OTLP 仅在 Compose 网络可达。其余业务端口发布在宿主 127.0.0.1:18081–18085，Prometheus 为 9090，Jaeger 查询/UI 为 16686。

从仓库根目录运行，需要 JDK 21、Docker Compose、Python 3.11+ 和 OpenSSL。首次配置会生成独立私钥、随机密码和服务凭据，并验证 Agent SHA-256。再次运行复用已有配置。保留 `.local/observability-compose/` 与对应的 MySQL 数据卷，以便后续继续使用。已有开发库、开发账号及主机业务进程可以独立运行。

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
.\mvnw.cmd -B -ntp package
python infrastructure/provision.py
docker compose --env-file .local/observability-compose/config.env config --quiet
docker compose --env-file .local/observability-compose/config.env up --build -d
docker compose --env-file .local/observability-compose/config.env ps
# 停止容器，保留持久卷
docker compose --env-file .local/observability-compose/config.env stop
```

`config --quiet` 校验语法且避免把展开的凭据写入终端。独立业务容器只等待项目内 MySQL 健康；新库会创建六个 Schema 和十二个受限账号，Flyway 由每个服务自己执行。停用故障模拟开关。Docker 日志按容器轮转（3 × 8MB）；在项目中以 `docker compose --env-file .local/observability-compose/config.env logs --no-log-prefix cart-service` 读取 Cart 的独立日志。Jaeger 内存保留至多 20,000 条 Trace，重启后清空；Prometheus 使用持久卷保留两天。

## 验证真实采集

检测端需要跨轮转、重启消费日志时，叠加仓库根目录的 `compose.log-files.yaml`。它把每个服务的 Spring JSON 日志写入单独的宿主目录。启动、读库和恢复操作见[日志采集说明](../docs/OBSERVABILITY.md#启用日志增量采集)。

在 [Prometheus](http://127.0.0.1:9090/targets) 检查六个独立目标。以 `service_name` 选择服务，例如 `business:latency_p95_seconds{service_name="cart-service"}`。请求率/5xx 率使用 2 分钟窗口。监控和健康请求从业务请求量排除。无业务样本时速率或延迟可能为空。在 [Jaeger](http://127.0.0.1:16686/) 按 `service.name` 查看真实 HTTP 客户端和服务端 Span，通过 `traceId` 与服务日志核对。

| 记录规则 | 单位或意义 |
|---|---|
| `business:up` | 每个静态目标 1/0；抓取失败同时触发 `BusinessServiceUnavailable` |
| `business:qps`、`business:errors_5xx_per_second` | 每秒请求数、每秒 5xx 数 |
| `business:error_ratio` | 非空请求窗口中的 5xx 比例 |
| `business:latency_mean_seconds`、`business:latency_p95_seconds` | 秒，P95 从真实桶估计 |
| `business:cpu_ratio`、`business:jvm_heap_ratio` | 进程 CPU 使用比例、JVM 已用堆/有效池最大容量 |

不可用测试与数据库 5xx 测试使用独立项目。以下命令在专用项目中启动六服务；先等待 `up{job="business"}` 的六个值均为 1，然后取业务读请求作为基线。第二条检查命令显式启用一次测试 MySQL 暂停，最长 45 秒看门狗，恢复后重新读取所有业务接口。测试脚本拒绝远程 Docker 和非指定项目/数据卷，不提供故障 HTTP 入口。

```powershell
# 用独立宿主端口避免与原生 Prometheus/Jaeger 验收冲突
$env:PROMETHEUS_HOST_PORT='19090'
$env:JAEGER_UI_HOST_PORT='26686'
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env up --build -d
python infrastructure/check-compose.py
python infrastructure/check-compose.py --pause-test-db-only
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env stop
```

单服务停机可在这一专用项目 `stop cart-service`，观察失败抓取、`business:up{service_name="cart-service"} == 0` 与告警，再 `start cart-service` 验证 `up=1`。业务特征随不可用门控退出查询。检测端可运行 `python detection-platform/metrics_snapshot.py --prometheus http://127.0.0.1:19090`，按实际宿主端口读取六条记录；已停服务的特征值为 null，每个缺失字段带有 `is_missing` 标记。

## 版本和原生复核

Compose 与 Dockerfile 固定 Prometheus 3.13.3、Jaeger 2.23.0、MySQL 8.4 和 Eclipse Temurin JRE 21 镜像的多架构 manifest digest。Java Agent 固定 2.33.1，下载时与构镜时分别核对 SHA-256。各镜像 pin 见根 `compose.yaml` 和 `infrastructure/business.Dockerfile`；镜像构建只接收应用 JAR 和 Agent。如既有进程锁住 JAR，可在独立构建目录 `.local/phase2-build` 生成同名模块/产物并设置 `OBS_JAR_ROOT=.local/phase2-build`。

Windows 原生可使用相同的 `infrastructure/prometheus/rules.yml` 和 `infrastructure/jaeger/config.yml`。将 Prometheus 配置六个目标改为本轮六个 loopback 地址，保留对应的 `service_name`。Prometheus 以 `--web.listen-address=127.0.0.1:<端口>`、独立 `--storage.tsdb.path` 启动；Jaeger 以 `--config infrastructure/jaeger/config.yml` 启动，默认只监听 loopback。每个 JVM 加 `-javaagent:<已验证 JAR>`、独立 `OTEL_SERVICE_NAME`、`OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`、`OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf`、`OTEL_TRACES_EXPORTER=otlp`、`OTEL_METRICS_EXPORTER=none` 与 `OTEL_LOGS_EXPORTER=none`。

| Windows amd64 文件 | SHA-256 |
|---|---|
| [Prometheus 3.13.3 ZIP](https://github.com/prometheus/prometheus/releases/tag/v3.13.3) | `acae8f2d71baab1acac7064a5af29c40ccb9843c1e7e32baa3d5c476ae7978c9` |
| [Jaeger 2.23.0 ZIP](https://github.com/jaegertracing/jaeger/releases/tag/v2.23.0) | `56eccf9d72df52b65fc1bcbe0cb3c9cd566681de99274f1e8ecf07a7f9bf9f4c` |
| [Java Agent 2.33.1 JAR](https://github.com/open-telemetry/opentelemetry-java-instrumentation/releases/tag/v2.33.1) | `e43a270df53c6f423e0ab157be9c27ccc01d5dc3232e162fe54777573db2f149` |

`promtool check config infrastructure/prometheus/prometheus.yml` 校验抓取与规则配置，`promtool test rules infrastructure/prometheus/rules.test.yml` 用小型合成序列验证缺失及零值逻辑。运行证据以实际业务请求、抓取和 Span 验收为准。
