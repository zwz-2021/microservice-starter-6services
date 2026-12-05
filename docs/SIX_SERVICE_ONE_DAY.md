# Phase 3.7：12 月 6 日六服务单日采集

按用户确认的 **2026-12-06 可连续运行 18–24 小时**准备。12 月 4 日 Product 候选只有 259/5/5 个拟合/校准/发布验证块，其数据在 12 月 6 日已超最近 24 小时，不拼入新日更训练。全部六服务同期采集，不按服务串行等待。

## 时间和冻结角色

建议北京时间 **00:10–05:30 之间启动**：00:10 启动约 18:15 完成封包，05:30 启动约 23:35 完成。尽量早开始，为启动、磁盘写入和请求延迟保留余量。18 小时负载计划不包含启动和最终 180 秒标签成熟；不能把计划时长当成实际有效样本量。

| 预分配角色 | 负载时长 | 每服务发布门槛 | 负载覆盖 |
|---|---:|---:|---|
| fit | 9 小时 30 分 | 256 个非重叠 120 秒块 | low / medium / high 各三分之一 |
| calibration | 4 小时 | 100 个非重叠块 | 同上 |
| release_validation | 4 小时 | 100 个非重叠块 | 同上 |
| test | 30 分钟 | 独立冻结测试，不用于选阈值或发布决策 | 同上 |

三档请求率为**每服务** 0.75、1.5、3 请求/秒，六个线程同时驱动。最低档预计每服务两分钟约 90 请求，实际仍须通过至少 50 请求和来源质量检查。理论最低有效时长为 `(256+100+100)×120 = 15 小时 12 分`；本计划增加质量损失余量，保持原门槛。设计中约 70%/15%/15% 是建议比例，本次按单日条件预先调整角色时长，不在观察分数后重分配。

`protocol.json` 在负载开始前冻结，记录角色、顺序、时长、档位和是否短采。每分钟保存实际成功计数和检查点。相邻角色支持区间跨界的窗口自动排除；故障、缺日志、低流量、不成熟和未对账片段不进入训练。某一分钟失败只影响相关窗口，不抹掉全天成功片段。

## 本机执行

正式目录为 `.local/phase37-six-20261206`。本机已有私有 Compose 凭据与缓存镜像；准备命令不启动服务，使用新的独立项目和 MySQL/Prometheus 卷，保留所有历史数据。

**本工作区已完成 prepare 和 plan-only，12 月 6 日直接执行下面最后一条 run 命令。** 前两条仅供新目录复现准备流程；当前正式批次尚未启动。

```powershell
$py = '.local/phase36-if-env/Scripts/python.exe'
$run = '.local/phase37-six-20261206'
# 新目录在首次运行前准备一次；已有 runtime.json 的目录不重复 prepare。
& $py -B scripts/run-six-service-day.py prepare --run-dir $run
& $py -B scripts/capture-six-service-day.py --run-dir $run --plan-only

# 12 月 6 日实际开始采集时执行，保持此进程运行。
& $py -B -u scripts/run-six-service-day.py run --run-dir $run
```

采集期间保持供电、Docker 正常运行和系统不休眠。入口启动恰好六个业务容器及 MySQL、Prometheus、Jaeger，等待健康检查后启动日志采集、15 秒原始特征采集和负载。到时停止本次进程与容器，保留卷和证据，等待标签成熟，逐服务与日志对账，封包、重放，再执行六服务离线更新。采集本身不自动发布模型。

默认业务回环端口为 36801–36806，Prometheus 36890，Jaeger 36886。Payment 36806 仅由本次生成的本地覆盖配置开放，仍要求 Order 服务凭据，基本 Compose 文件不变。端口冲突时用新的目录执行 prepare 并设置 `--first-port`、`--prometheus-port`、`--jaeger-port`；不要停止不属于本次的进程。

运行器使用本机已缓存的 `phase33-20261129t110429z-<服务>:latest`，准备时解析并固定镜像 ID；另一机器先按既有基础设施文档构建镜像、准备凭据，并通过 `--image-prefix` 指定自己的六镜像前缀。不会自动构建或下载缺失镜像。

## 真实负载范围

先通过现有 API 注册测试账号、创建商品和库存、加购、下单、支付，确认 Order 为 PAID、Payment 为 SUCCESS。长时阶段读取本人信息、商品详情、库存、购物车、订单详情，以及已持久化支付记录。用户 JWT 在到期前刷新，凭据只存在内存和忽略的私有环境文件中。

Payment 的持续负载是以 Order 调用身份执行的 `GET /internal/payments/by-order/{orderId}`，不是重复扣款，也不是持续结算完整购物链。一次建档交易验证真实业务路径，随后只读负载用于六服务正常模型基线；不能由此宣称覆盖所有业务工况或故障检出率。

## 查看、停止和保留证据

```powershell
& $py -B scripts/run-six-service-day.py status --run-dir $run
Get-Content "$run/progress.json"
& $py -B scripts/run-six-service-day.py stop --run-dir $run
```

`stop` 写停止请求，运行器结束本次负载和容器，保留已完成分钟与未封尾的请求证据。不自动续写已启动的批次；若意外中断，先保留原目录，再准备新批次，不能重跑覆盖原文件。只有完整保留了角色、采集证据和日志的片段才可审核入集。

`finalize --run-dir $run` 用于负载已结束且至少成熟 180 秒后的人工重试，不修改原始标签。缺少任何角色的早停批次可封存，但不能据此生成完整日更候选。若监督进程被强制杀死，先核实该项目进程已停，再处理尾行和日志；不能把不完整 JSONL 当作完整采集。

| 文件 | 用途 |
|---|---|
| `runtime.json` / `preflight.json` / `compose.json` | 本地项目、回环端口、独立卷、固定镜像 |
| `protocol.json` / `labels.json` / `progress.json` | 预分配计划、实测片段、采集进度 |
| `requests.jsonl` / `fixture.json` | 脱敏请求结果与真实支付实体，不含原始凭据 |
| `frames.jsonl` / `logs.sqlite` / `logs/` | 原始指标时间、来源质量和日志证据 |
| `reconciliation.json` / `reviewed-labels.json` | 逐服务逐路由的请求数对账及审核后的标签 |
| `sealed/` / `split-plan.json` / `archive-locations.json` | 可重算归档、冻结切分和来源位置 |
| `daily-update/<service>/coverage.json` / `daily-result.json` | 各服务各角色缺口、候选路径或失败原因 |

这些文件均在忽略目录；正式提交仅纳入代码、测试和简要验收记录，不提交全天数据、模型或密钥。

## 日更、影子评分和模型切换

```powershell
& $py -B detection-platform/feature_batch.py replay "$run/sealed"
& $py -B detection-platform/six_service_update.py --plan "$run/split-plan.json" --locations "$run/archive-locations.json" --workspace "$run/recheck" --check-only
```

上例重现冻结截止时刻的结果，不代表未来仍满足最近 24 小时。新一天更新必须给出新的实际截止时刻和预分配数据清单。每个服务独立检查 256/100/100 块，充分时生成 `OFFLINE_CANDIDATE`，不足为 `BLOCKED`；读档或训练错误为 `FAILED`，其他服务继续。三者均不等于已发布。

注册器参数在子命令前，下面以 Product 为例。`stage` 输出内容哈希 `version`，随后使用这个真实值执行 shadow/promote。六服务分别操作。

```powershell
$registry = '.local/phase37-models'
& $py -B detection-platform/if_registry.py --registry $registry --service product-service stage "$run/daily-update/product-service/candidate"
# 将上一命令返回的完整 version 保存至 $version。
& $py -B detection-platform/if_registry.py --registry $registry --service product-service shadow $version
& $py -B detection-platform/if_registry.py --registry $registry --service product-service promote $version
& $py -B detection-platform/if_registry.py --registry $registry --service product-service status
& $py -B detection-platform/if_registry.py --registry $registry --service product-service rollback
```

注册器只加载可信本地目录下的模型。按服务保存不可变工件，验证模型、报告、切分、依赖版本与摘要，模型/特征/校准整体原子切换。发布影子检查在冻结的 release_validation 上用相同向量比较候选和有效旧模型，不使用最终 test。除样本和三档覆盖外，首版固定要求验证窗分数严格高于 0.7 的比例不超过 10%；这是预设工程准入条件，不是已测精度。发布时重新计算，不能手改 `passed` 绕过门槛。异常中断留下 `.writer.lock` 时，核实没有写入进程后再处理，不自动抢锁。

此影子准入属于**归档回放**。另有在线消费入口，可在同一真实输入上比较活动版和指定影子版本，不训练、不写正式告警：

```powershell
& $py -B detection-platform/if_stream.py "$run/frames.jsonl" --registry $registry --follow
# 指定已登记版本时可附加 --shadow "product-service=$version"。
```

无有效模型时输出 `rules_only`；它表示 IF 不可用，应由已有规则进程提供规则结果，本入口本身不会运行规则告警。模型距实际拟合数据末端超过 48 小时、文件损坏、来源过期或版本不兼容时不给 IF 分数。回滚不延长年龄，也不会关闭告警。Flask、融合和监控 Vue 仍属后续阶段。

## 验收边界

12 月 5 日的短采只验证链路与缺口拒绝，正式 18 小时数据须在 12 月 6 日实际采得后才可判断六服务能否发布。受控测试中的成功发布和回滚只能证明代码行为，不能代替真实六服务模型发布。Phase 3.7 在真实完整数据、成功发布与回滚证据补齐前保持未完成。
