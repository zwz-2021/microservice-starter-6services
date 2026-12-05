# 可观测性数据契约（六业务服务）

2026-12-05：新增六服务单日正常采集入口与按服务 IF 日更/注册/评分组件。业务指标、四维特征版本 `if_core4_v1`、15 秒采样、120 秒 HTTP 支持区间、日志事件格式及 SQLite schema 保持不变。新协议字段只补充本地实验归档的角色追踪。受控测试已覆盖发布、拒绝及回滚，真实六服务长期采集与模型发布仍待 12 月 6 日执行并验收。[单日采集说明](SIX_SERVICE_ONE_DAY.md)

2026-11-06：六个 Spring Boot 进程各自提供 `GET /actuator/prometheus`，用 Micrometer 记录服务端请求、JVM 和进程指标。每个 Compose 业务容器启动时加载 OTel Java Agent，将实际 HTTP 调用导出到 Jaeger。六服务既可整套运行，也可逐服务启动。启动方法见[本地 Compose 说明](../infrastructure/README.md)，实测见[本轮验收记录](validation/observability-2026-11-06.md)。

## 监控对象
必须完整覆盖且标识以下 `service.name`：`user-service`, `product-service`, `inventory-service`, `cart-service`, `order-service`, `payment-service`。这是 **6 个业务服务** 的清单；Gateway、数据库、Prometheus、Jaeger、检测平台本身可监控，但不计入。

## Metrics
- 六服务分别导出请求率、5xx 率、平均延迟、P95、CPU、JVM 内存率等实际支持的指标。
- 抓取间隔初始建议 15 秒，检测周期 15 秒，窗口 60–120 秒，后续验证调整。
- 使用 Actuator/Micrometer，先核对 Prometheus 中真实 metric 名称，确认 histogram bucket 实际存在。
- 不要以 userId、cartId、orderId、traceId 等高基数字段作为 Prometheus 标签。

| 检测端字段 | Prometheus 记录规则 | 原始样本与单位 |
|---|---|---|
| availability | `business:up` | 固定目标的 `up{job="business"}`，1 表示抓取成功 |
| request_rate | `business:qps` | `http_server_requests_seconds_count` 的每秒请求数 |
| errors_5xx_per_second / error_rate | `business:errors_5xx_per_second` / `business:error_ratio` | `status=~"5.."` 请求数/秒，以及占当期业务请求的比例 |
| avg_latency_seconds / p95_latency_seconds | `business:latency_mean_seconds` / `business:latency_p95_seconds` | 请求耗时 `_sum / _count` 的速率之比，以及 `_bucket` 计算的 P95，单位秒 |
| cpu_usage | `business:cpu_ratio` | `process_cpu_usage`，0–1 |
| jvm_memory_ratio | `business:jvm_heap_ratio` | `jvm_memory_used_bytes{area="heap"}` 总和除以已定义的正堆上限总和 |

每个进程的 `spring.application.name`、Agent 的 `service.name`、Prometheus 的 `service_name` 取同一个服务名。Compose 用六个固定目标抓取，每 15 秒求值一次，HTTP 速率和直方图采用两分钟窗口。业务请求统计排除 Actuator 探针和 Prometheus 自身抓取；HTTP 的 `uri` 使用路由模板。完整表达式见[记录与告警规则](../infrastructure/prometheus/rules.yml)。

在仓库根目录执行 `python detection-platform/metrics_snapshot.py --prometheus http://127.0.0.1:9090`。检测端在同一查询时刻读取上述规则，输出六条以 `service.name` 标识的记录，每个值附有 `is_missing`。也可在 Prometheus 查询 `business:latency_p95_seconds{service_name="cart-service"}` 单独查看一个服务。

### 运行抓取可用性规则

从仓库根目录运行以下命令。默认每 15 秒查询六个目标，Ctrl+C 退出。参数可按秒调整。

```powershell
python detection-platform/availability_monitor.py --prometheus http://127.0.0.1:9090 --trigger-seconds 30 --recovery-seconds 30
```

首条规则 `TARGET_SCRAPE_FAILED` 在一次即时查询中配对原始 `up{job="business"}` 和 `timestamp(up{job="business"})`。每轮输出一行 JSON。外层 `evaluated_at` 是查询时刻，服务行的 `source_time` 是抓取时刻，均为 UTC Unix 秒。只有同一目标的值与抓取时间才能配对。每个服务独立计时，`events` 仅在首次达到触发或恢复条件时输出 `OPENED` 或 `RECOVERED`。

| 观测 | 输出与计时 |
|---|---|
| 新鲜且向前的 `up=0` 或 `up=1` | 按抓取时刻判断持续时间。触发和恢复默认各 30 秒，年龄上限为 45 秒，相邻有效抓取及其观测的间隔上限为 20 秒。可用 `--max-age-seconds`、`--max-gap-seconds` 调整。 |
| 重复或乱序样本 | 返回对应的 `quality_reason`，分数为 null。反复读到旧点直至超出连续性上限时，中断计时。 |
| 查询成功，目标缺失、值无效、同一服务出现多个目标或样本过期 | 受影响服务给出原因，清空待触发或待恢复计时。已开启的告警继续等待恢复证据。 |
| Prometheus 查询失败 | 整轮仅输出一条 `platform_fault`，类型为 `COLLECTOR_QUERY_FAILED`。该轮没有服务结果或开关告警事件，中断期间的时间不计入持续时长。 |

传入 `--rounds N` 可限制查询次数；再传入 `--replay-start` 和带时区的 ISO 时间时，从保留该时段数据的 Prometheus 按指定间隔回放。有限轮次执行结束后，任何一轮查询失败均使进程返回 1。规则状态保存在本次进程内。初次运行和重启后均从新观测开始计时。安装与测试命令见[检测端环境说明](../detection-platform/README.md)。

### 连续特征采集与离线回放

先启动指标采集与[日志采集器](#启用日志增量采集)。在另一个终端运行以下命令，每 15 秒采一轮，按 Ctrl+C 可在已落盘的轮次处结束。加 `--start` 和 `--rounds` 可从指定 UTC 时刻读取仍被 Prometheus 和日志库保留的历史。

`feature_capture.py --stop-file <路径>` 支持由监督进程结束采集。文件出现后不启动下一轮；已开始的查询完成整帧写入并 flush 后退出，等待下一轮时至多每秒检查停止标记。该选项不改变 JSONL 帧格式，停止文件和原始证据均由本次运行目录管理。

```powershell
python detection-platform/feature_capture.py --run-id my-run --prometheus http://127.0.0.1:9090 --log-db .local/log-events.sqlite --output .local/my-run.jsonl
python detection-platform/feature_batch.py pack --frames .local/my-run.jsonl --labels .local/labels.json --output .local/my-batch --fill previous
python detection-platform/feature_batch.py replay .local/my-batch
```

采集器先在查询上界前 45 秒内读取 recording rules 的原始点，以同组 `business:up` 的最新实际记录时刻为 `t`。再在 `t` 读取底层样本，并用相同的 `(t−120s,t]` 查 HTTP 特征和日志计数。CPU、堆和可用性保留时点语义。各字段的记录时间必须匹配 `t`；旧值保留在原值栏并给出 `RECORD_TIME_MISMATCH`。没有可用的求值时间时只记录本轮平台故障。采集按固定 UTC 网格调度，在线查询额外等待 3 秒，便于日志来源完成封口观测。`queryUtc`、实际读取时间 `readUtc`、求值时刻与底层抓取时间分别保存。

| 证据与字段 | 解释 |
|---|---|
| `source_quality` | 保存原始 `up` 点、成功抓取数、覆盖率、时间跨度和最大缺口。两分钟预期 8 次抓取，HTTP 窗需覆盖至少 80%、跨度至少 90 秒、含两端的最大缺口不超过 30 秒。证据文件另存 HTTP 计数、求和、直方图、CPU 和堆各自的底层样本时刻。 |
| `request_count_estimate` | 已排除探针的业务 QPS × 120。它是 counter 速率外推的估计值。计数序列缺失时保留 null，观测到的零流量保留 0。P95、平均延迟与错误率的有效观测要求估计请求数至少为 50。 |
| `features` | 每项保存有限原值 `raw_value`、记录时间、源时间、有效值 `value` 和缺失原因。非有限数值编码为 null 并注明原因。可选择 `none`、`previous` 或 `window_mean`；后两种仅从过去 120 秒同服务的有效原始观测生成 `display_value`，并保存填补方法及源窗口时刻。 |
| `availability_rule`、`valid_core4`、`normal_eligible` | 可用性规则重放原始抓取，数据中断清除连续计时。四维有效要求请求率、P95、错误率和 CPU 都有有效观测。正常候选还须有完整的成功负载标签、健康抓取、完整且无错误的业务日志、无 5xx、正常的规则判定，以及至少 180 秒的标签成熟时间。 |

负载、故障与恢复标签采用 UTC 半开区间 `[startUtc,endUtc)`。样本标明其整个 120 秒支持区间足以覆盖的负载，跨阶段窗口单列为 `low->medium` 等。故障和恢复沿实际目标归因；整个批次中与这些区间相交的窗均排除出正常候选，以覆盖跨服务影响。数据质量与正常准入分别统计。负载标签由本地驱动保存实际请求和成功数，故障归档可通过 `pack --outage <文件>` 合入。

交付包的 `manifest.json` 保存 runId、六服务、UTC 范围、标注区间、观测策略、分组统计与 SHA-256。`evidence.jsonl.gz` 保存每次查询和逐轮日志来源质量。`samples.jsonl.gz` 每行是一个服务的唯一求值窗口，按 `runId + queryUtc + service.name` 可回查依据。离线回放会验证两个文件的哈希，重建所有样本、状态转换及汇总，并逐行比对。见[真实批次清单](../experiments/samples/phase33-20261129t110429z/manifest.json)。

### 六服务单日负载证据

`scripts/run-six-service-day.py` 建立独立九容器、新卷和日志目录，启动日志增量采集与特征采集后调用 `capture-six-service-day.py`。先通过真实交易生成持久订单与成功支付，再同时对 User、Product、Inventory、Cart、Order 和 Payment 的现有读取路径施加低/中/高三档负载。目标速率按每个服务记录，不把六服务合计速率当成单服务 QPS。Payment 使用回环端口与 Order 服务凭据进行内部 GET，标签明确这是持久支付查询负载，不等于同数量的新建支付。

负载在采前写出 `protocol.json`，标签保存 `protocolSha256`、预先分配的 `fit`/`calibration`/`release_validation`/`test` 角色、步骤索引及每服务实际请求结果。每分钟独立保留一段标签；封包时按该段 UTC 区间和业务路由，逐服务核对驱动成功数与日志库真实完成事件。未完成、请求失败或日志对账不一致的区间不能确认为正常。控制停止后完成日志尾部读取、标签成熟和证据封包，保留原始数据与不合格原因。

封包核对协议摘要和实际负载步骤，切分复用原角色并为间隙显式标 `excluded`；新日更入口再次拒绝协议角色与切分的冲突。角色边界处仍需排除跨界的 120 秒支持区间。训练/发布的 256/100/100 门槛与日志质量、源覆盖、请求数至少 50 的门控并行生效；任何目标负载或长运行时长都不预先保证合格样本数量。运行与停止命令见 [单日采集说明](SIX_SERVICE_ONE_DAY.md)。

### IF 连续评分输出

`if_stream.py <frames.jsonl> --registry <本地注册表> --follow` 从已有采集文件构建六服务特征并预测；可重复添加 `--shadow SERVICE=VERSION` 对相同输入试算候选。输出服务、查询时间、窗口末端、特征版本、质量原因及活动/影子结果。结果包含版本、状态、模式、原始/校准分数和原因；缺测、过期、特征不兼容或模型失效时分数为 null，降为 `rules_only`。默认用当前时间验证新鲜度，历史回放必须显式 `--replay`。

该入口始终 `emitsAlerts=false`，不训练、不发布、不写告警 SQLite；流式影子输出也不能替代注册表对冻结发布验证集的准入重算。注册、影子审核、发布和回滚的命令见 [检测端说明](../detection-platform/README.md#六服务按日候选注册与在线评分)。

## Logs
六服务统一 JSON：`timestamp`(UTC), `service`, `level`, `traceId`, `errorType`, `message`, `environment`。
- 错误类型：TIMEOUT、DB_CONNECTION_FAILURE、HTTP_5XX、AUTH_FAILURE、INVENTORY_CONFLICT、OTHER。
- 记录日志偏移/去重，处理轮转；隐藏用户密码、token 和敏感信息。

应用日志每行一个 JSON 对象。请求事件 `message=http_request` 附带 `requestId/method/route/status/durationMs`，保留路由模板；请求体、查询串、Authorization 和服务凭据不在该事件中。Agent 运行时优先读取活动 Span；无 Agent 时仅可关联有效的入站 W3C 头，无法推断 Jaeger 中一定存在 Span。启动/后台日志可以有 `traceId=null`。JVM/Agent 自身的启动诊断可能独立写 stderr。

Compose 的控制台日志按 8 MiB、3 文件轮转。检测端使用独立的 Spring 应用日志文件，读取端停机期间服务仍可写入。2026-11-29 的[验收记录](validation/log-collector-2026-11-29.md)覆盖六服务实时文件采集，以及真实请求日志的轮转与重启回放。

### 启用日志增量采集

在仓库根目录、已按[本地观测栈说明](../infrastructure/README.md)准备好镜像及私有配置后运行：

```powershell
docker compose --env-file .local/observability-compose/config.env -f compose.yaml -f compose.log-files.yaml up -d
python detection-platform/log_collector.py --log-dir .local/service-logs --db .local/log-events.sqlite --follow
```

附加的 Compose 文件为每个业务容器挂载单独的宿主目录，文件名为 `<服务名>/<服务名>.log`。Linux 宿主请预先让运行容器的 UID 65532 对其所属日志目录有写权限。自定义 `OBS_LOG_ROOT` 时，将同一目录传给 `--log-dir`。原生运行时也可使用平铺目录，例如在 Product 的启动终端设置 `$env:LOGGING_FILE_NAME="$PWD/.local/service-logs/product-service.log"`，其余五个进程分别设置本服务名。同一服务只选择一种布局。

需要 Python 3.11+，仅依赖标准库。先创建输入目录及数据库的父目录。首次扫描读取仍保留的日志，省略 `--follow` 执行一次；持续模式默认每 2 秒扫描，可用 `--interval` 调整，Ctrl+C 退出。重启使用相同的日志根目录和 SQLite 路径。每轮按服务输出新增事件数 `inserted`、已跳过的完整坏行数 `rejected`、当前活动文件是否缺失 `missing`。文件不存在时仍补读可见归档；这个标记反映日志源状态，服务的在线状态使用 Prometheus 的 `up`。

采集器以 UTF-8 换行为事件边界。半行留待下次补全；无效 JSON、服务名不符或超过 256 KiB（含换行）的完整行计入拒收，后续有效行继续处理。支持原生应用 JSON 和已导出到文件的 Docker `json-file` 封装。SQLite 的 `log_events` 可按 `service, timestamp` 查询；时间统一到 UTC 并保留纳秒。HTTP 事件保留路由模板、状态、耗时及关联 ID。后台自由文本只记为 `application_log`。需要按业务接口统计时，应过滤 Actuator 探针。

```sql
SELECT service, timestamp, route, status, duration_ms, error_type
FROM log_events WHERE message = 'http_request' AND status >= 500
ORDER BY timestamp DESC LIMIT 20;
```

### 按服务查询日志窗口

采集期间记下要查询的 UTC 起止时间。下面示例读取 Cart 的 120 秒窗口；将两个时间替换成实际采集区间内的时刻。

```powershell
python detection-platform/log_window.py --db .local/log-events.sqlite --service cart-service --start 2026-11-29T04:00:00Z --end 2026-11-29T04:02:00Z
```

分窗按应用事件时间取 **左开右闭** 的 `(start, end]`。输入可带 UTC 偏移，边界统一到九位小数的 UTC。相邻窗口共享的端点归前一窗。每次查询在同一 SQLite 只读快照中读取质量与事件。迟到行提交后重查会修订包含其事件时刻的窗口；重扫已提交的文件不会再次插入该行。

| 字段 | 计数口径 |
|---|---|
| `log_error_count` | 每条符合任一条件的事件计 1 次：类型为 `TIMEOUT`、`DB_CONNECTION_FAILURE` 或 `HTTP_5XX`，请求状态为 500–599，或后台日志为 ERROR 且类型为 `OTHER` 或空。正常请求、普通 WARN、单纯的认证失败或库存冲突不计。 |
| `timeout_count` | 错误事件中显式标成 `TIMEOUT` 的条数，含 Order 以 WARN 记录的下游超时。一个 504 同时带 TIMEOUT 时，两项各加 1。 |

两个字段均排除路由为 `/actuator` 或位于 `/actuator/` 下的请求，包括探针自身的 5xx。采集器保留已知探针路由，把其余 Actuator 子路由归一为 `/actuator`。计量单位是日志行，同一调用的后台超时与请求完成日志可以分别计数。探针、普通请求和后台日志仍计入该轮入库行数。

查询返回每项的 `is_missing`、原因列表 `missing_reasons` 和所用的逐轮 `source_quality`。质量时间 `observed_at` 取采集轮开始时刻。查询包含窗首或之前最近一轮、窗尾或之后最早一轮，以及两者之间的全部轮次。默认容许相邻轮次最多间隔 30 秒，以容纳 15 秒采集节奏的一次延迟；可用 `--max-gap-seconds` 调整，返回值保留实际采用的上限。

| 观测结果 | 窗口返回值 |
|---|---|
| 两端有观测，各轮均完整，间隔符合上限 | 返回整数。空活动文件、只有成功请求或只有探针时，两项都为 0。 |
| 观测未覆盖窗首或窗尾、轮次间隔过大、服务未完成该轮事务 | 两项均为 null，原因分别为 `unobserved_start`、`unobserved_end`、`collection_gap` 或 `round_not_collected`。库中尚无质量历史时为 `no_source_history`。 |
| 活动文件缺失、读源出错、拒收行、归档交接等待、游标不连续 | 两项均为 null，原因分别为 `source_missing`、`source_read_error`、`rejected_lines`、`deferred_archive` 或 `source_discontinuity`。同窗可返回多个原因，具体读源错误保留在对应轮次的 `error`。 |

质量记录保留当时能核实的来源状态。盘点失败时 `missing` 可为 null，具体原因见 `error`。文件恢复后，历史窗口内的缺失仍可查。首次采集以前的归档可以补读事件，但没有同期的质量记录可证明那段窗口完整。库内采集轮时间须单调不减；从头按原时钟回放一批数据时使用独立临时库。

零值只涵盖查询时已提交的完整行。半行补完或迟到行到达后，重查可得到新值。两次健康扫描之间的保证以源文件追加写入、归档保留至补读为前提。

### 轮转与恢复边界

- 支持同目录数字归档（如 `.log.1`）及 Spring 日期加序号归档（如 `.log.2026-11-29.0.gz`）。普通文件按文件身份和已提交的字节偏移续读。事件与游标按服务在同一事务提交，失败后整段重读。两个内容相同的独立行仍分别计数。
- gzip 改变文件身份。采集器核对已提交前缀的摘要，继承唯一匹配的游标。源文件和压缩副本同时可见时，`deferred` 表示压缩交接仍在等待。多个候选前缀相同且无法辨别时报告 `ambiguous_archive`；需核对保留的归档。未写完或损坏的 gzip 会使该服务本轮回滚，其他服务可继续，持续模式下一轮重试。
- 无损续读要求来源使用追加写入、保留完整轮转文件，直到检测端赶上，并在已压缩的归档发布后保持其内容不变。截断后若已提交边界发生变化，`discontinuities` 会提示并从新内容开头读取。原地覆盖、采集前已删除的归档，以及超过保留期的停机都会使部分历史无法恢复。SQLite 文件随保留的事件增长，应为本地实验预留空间；轮转输入时请保留对应的采集数据库。

## 规则告警与回放

从仓库根目录运行。先启动 3.3 连续采集器创建观测 JSONL，再用下面第一条命令跟踪新增完整行。重启时使用相同文件和结果库，规则进程从文件开头重建窗口历史，已提交进度由 SQLite 去重。去掉 `--follow` 可处理已经写完的文件。每个文件限一个 runId、查询时刻递增，跟踪期间只追加。

```powershell
python detection-platform/rule_stream.py .local/my-run/frames.jsonl --db .local/my-run/alerts.sqlite --follow
python detection-platform/rule_replay.py experiments/samples/phase34-startup-20261129t114313z --db .local/rule-demo/alerts.sqlite
```

第二条命令用于独立复跑。它先校验两个 gzip 的 SHA-256，再按原始证据逐窗重算、核对样本和清单总数，然后按查询顺序处理窗口与平台查询失败轮次。相同环境的多个批次按时间顺序使用同一结果库。若需从较早的时刻独立验证一段历史，指定新的结果文件。

每次已提交的转换输出一行 JSON，含 `transition`（`OPENED` 或 `RECOVERED`）、事件 `id`、`service`、`rule_id`、对应 `value`、`threshold` 以及观测时刻 `observedUtc`。正常读至文件末尾时，汇总本次读取的 `windows`、`platformFaults` 及新增转换数 `opened`、`recovered`。写入失败时命令以非零码退出，修复写入条件后用相同输入和库重跑。控制台在提交后输出，若进程在提交后、输出前退出，可从库中查询已提交的事件。

以下查询按服务和 UTC 开启时间查找事件。开关两端的证据引用可用 `runId, queryUtc, service.name` 在保留的原始 JSONL 或归档中定位。请随结果保留对应观测文件。[五条规则的门槛和有效输入](DETECTION_DESIGN.md#phase-34-五条服务规则)

```sql
SELECT id, rule_id, trigger_value, threshold,
       datetime(fired_at, 'unixepoch') AS fired_utc,
       datetime(recovered_at, 'unixepoch') AS recovered_utc,
       trigger_evidence, recovery_evidence
FROM alerts
WHERE service = 'product-service' AND fired_at >= unixepoch('2026-11-29')
ORDER BY fired_at;
```

## 滑动统计基线回放

从仓库根目录运行。先单独回放 Product，再省略 `--service` 以相同参数处理六个服务。标准输出每行是一条服务窗口的 JSON；`--output` 可将结果写入一个新的 UTF-8 JSONL 文件，父目录须已存在。

```powershell
$batch = 'experiments/samples/phase35-product-20261129t120429z'
New-Item -ItemType Directory -Force .local | Out-Null
python detection-platform/stat_replay.py $batch --service product-service --output .local/product-p95.jsonl
python detection-platform/stat_replay.py $batch --output .local/six-service-p95.jsonl
python detection-platform/stat_replay.py experiments/samples/phase33-20261129t110429z --service product-service
```

每次从一个校验通过的批次独立建基线。默认 `--profile default` 使用 30 分钟历史与 3 分钟隔离。另有 `--profile short` 供 5 分钟历史的敏感性对照，它保留 3 分钟隔离、至少 100 个估计请求的 P95 门槛及相同的尺度参数。结果逐行带有 profile。

| 字段 | 含义 |
|---|---|
| `service.name, metric, feature_version, policy_version, window_end` | 服务、指标、输入特征版本、统计策略版本和记录时刻。按 `runId, queryUtc, service.name` 回查归档证据。 |
| `raw_value, value, input_reason, request_count_estimate` | 记录规则原值、满足统计门槛的当前 P95（秒）、缺项原因及两分钟请求量估计。 |
| `baseline_state, baseline_at, history_first, history_last, history_points, coverage, span_seconds` | 当前基线状态、引用的基线计算时刻、历史两端、点数、网格覆盖率和跨度。冻结或过期时仍显示最后可信基线的来源。 |
| `mad, zscore` | 各含 `center, dispersion, scale, deviation, score`。原始离散量分别为 MAD 与样本标准差，`scale` 是应用换算及下限后的尺度。`deviation` 表示满足最小变化量后向上偏离了几个尺度；`score` 归一化到 [0,1]。 |
| `reason, admission_reason, guards` | 无法给出分数的原因、当前点准入结果，以及本轮实际观测到的规则或质量信号。冷启动或过期时两种分数均为 null。 |
| `labels, platform_fault` | 负载、故障和恢复标签供事后对照。失败查询没有服务窗，下一条服务记录引用最近一次失败的时刻和原因；完整查询序列保留在原始证据中。 |

一个窗口即使能用冻结基线评分，也可能因观察到服务错误而拒绝进入候选队列。两种方法共用准入决定，逐窗输出可按同一 `window_end` 比较。[公式与准入参数](DETECTION_DESIGN.md#phase-35-滑动统计基线)

## Traces
OpenTelemetry Java Agent -> Jaeger；覆盖 Cart->Product、Order->Cart/Product/Inventory/Payment 等真实 HTTP 调用。User 登录的 Trace 可以独立于交易链路；不应为了“六服务出现在一个 Trace”人为引入无业务必要的依赖。

Compose 内经 OTLP HTTP/protobuf 向 `http://jaeger:4318/v1/traces` 发送，宿主仅在回环端口提供 UI。Java HTTP Client 由 Agent 注入出站 CLIENT Span 的上下文。Jaeger 入库前删除原始路径、查询串及 SQL 文本，保留 HTTP 路由和 Span 父子关系。验收以同一 Trace 内下游 SERVER 的 `parentSpanId` 是否等于调用方 CLIENT 的 `spanId` 为准。Jaeger 使用有界内存，重启后可按验收脚本重新产生样本。

## 缺失值
缺失不等于零，填补值须保留 `is_missing`。服务停止造成的 scrape 失败要单独产生可用性信号。

已有流量但无 5xx 时错误率可以为零。目标健康、窗口无请求时，请求率可以为零，延迟和错误比例缺失。单个服务完全停止后静态目标仍存在，`up=0` 触发 `BusinessServiceUnavailable`，所有业务特征返回 null。若 Prometheus 还没有该目标的样本，availability 本身也为 null；Prometheus 查询连接失败则报告采集失败。抓取失败提示需要检查服务或采集网络，单凭该信号不能判定根因。
