# 规则检测器设计与选型对比方案

日期：2026-11-23。适用范围：六个真实 Spring Boot 业务服务，以及独立的 Python Flask 异常检测平台。本文是实施提案；配置、字段、表结构和阈值示例均需在对应小任务中实现与验证。

**推荐采用 Prometheus 计算窗口特征，Python 执行声明式规则与告警状态机，SQLite 保存状态和证据，Vue 展示结果。** 首版使用规则模式，随后接入 Statistics 与 Isolation Forest。保留现有 Prometheus 基础告警作为运维观测入口，暂不增加 Alertmanager、Grafana、Drools 或 Flink 部署。

这一选择利用了仓库已有的指标采集和两分钟聚合，也便于统一解释、缺失处理、算法评分与实验回放。主要实现工作在时间语义、状态恢复和证据留存；阈值比较本身只占很小一部分。

## 1 需求与当前基础

### 1.1 任务书要求和工程选择

最新任务书 [微服务异常检测系统(2).docx](<reference/微服务异常检测系统(2).docx>) 要求规则检测高错误率、长响应时间和资源不足；三种检测方法输出统一到 0–1，严格超过 0.7 的记录进入告警队列；通过 20–30 次故障注入评价告警正确比例、召回率、延迟和误报率。

任务书建议 6–10 个模拟微服务。恰好六个真实业务服务及其名称来自用户约束：user-service、product-service、inventory-service、cart-service、order-service、payment-service。Flask、Prometheus、SQLite 和监控页面不计入六个业务服务。

任务书没有规定具体规则引擎、CPU 阈值、最小请求数、三算法融合权重或准确率目标。这些参数应作为可版本化的工程选择，通过独立验证数据确定。[需求追踪](REQUIREMENTS.md)和[现有检测设计](DETECTION_DESIGN.md)是实施依据。

### 1.2 仓库现状

| 能力 | 当前情况 | 对设计的影响 |
|---|---|---|
| 指标采集 | 六个固定目标，15 秒抓取、15 秒规则求值 | 沿用现有节奏，避免另建采集体系 |
| 特征聚合 | 8 条 recording rules；HTTP 使用 2 分钟窗口 | 复用 QPS、5xx、均值/P95、CPU、堆内存等 |
| 现有告警 | 一条 `BusinessServiceUnavailable`，表达式 `up == 0`，无 `for` | 只能证明抓取失败；首次满足即活跃，尚未做持续时间过滤 |
| Python 数据读取 | 同一查询时刻读取六服务快照，保留 `is_missing` | 可作为规则输入适配层 |
| 数据质量元信息 | 尚无请求数、窗口覆盖率和原始样本新鲜度输出 | 需要先补齐，否则低流量与陈旧数据会影响判断 |
| 规则引擎与模型 | Rules、Statistics、IF 尚未实现 | 先建立可测试的规则闭环 |
| 日志 | 已有结构化 JSON；消费端断点、轮转、去重待实现 | 日志规则作为下一阶段，首版不假定已有日志计数 |
| 持久化和页面 | 检测 SQLite、Flask API、监控 Vue 仍待实现 | 现有业务 Vue 页面不能当作监控平台验收证据 |

代码依据：[Prometheus 配置](../infrastructure/prometheus/prometheus.yml)、[记录与告警规则](../infrastructure/prometheus/rules.yml)、[快照读取](../detection-platform/metrics_snapshot.py)、[快照测试](../detection-platform/test_metrics_snapshot.py)。已运行的观测验证见 [2026-11-06 验收](validation/observability-2026-11-06.md)，不代表规则检测效果已经验证。

## 2 规则检测器如何工作

规则检测器的输入是一段时间内的观测事实，输出应同时回答：哪个服务异常、触发了什么条件、持续多久、证据是否可靠、异常程度如何、建议检查什么。

例如，“错误率超过 5% 就告警”需要补充以下约束，才能用于实际系统：

1. 错误率指两分钟内 HTTP 5xx 的比例，分子分母使用相同服务、窗口和请求过滤条件。
2. 目标抓取正常，数据未过期，窗口覆盖充分；请求数和错误数达到最低门槛。
3. 比例持续超过阈值 60 秒，才进入告警状态。
4. 比例降到恢复阈值以下并持续一段时间，才认定恢复。
5. 重复观测合并为同一次告警；数据中断保留未恢复状态，并说明观测中断。
6. 保存实际值、阈值、时间窗、样本量和规则版本，支持复核与回放。

### 2.1 检测逻辑的选择

| 逻辑 | 示例 | 优点 | 局限 | 本项目选择 |
|---|---|---|---|---|
| 单点固定阈值 | CPU > 85% | 简单、解释直接 | 短暂尖峰容易误报 | 只作对照基线或即时观测 |
| 阈值加持续时间 | CPU > 85% 持续 120 秒 | 过滤短时波动 | 增加发现延迟 | 首版核心 |
| 进入与恢复双阈值 | P95 > 1 秒进入，≤ 0.7 秒恢复 | 减少阈值附近反复开关 | 需要持久状态 | 首版核心 |
| 比例加样本门槛 | 5xx 比例 > 5%，请求数 ≥ 50 | 避免一次失败放大为严重故障 | 低流量时可能无法评价 | 首版核心，显式展示样本不足 |
| 多条件组合 | CPU 高且延迟高 | 能增强“资源压力影响请求”的解释 | AND 过多会漏检，OR 过多会误报 | 保留基础规则，再生成组合解释 |
| 历史基线或动态阈值 | 当前值偏离正常历史 MAD | 适应不同服务和负载 | 基线污染、冷启动、解释更复杂 | 交给 Statistics 检测器 |
| SLO 错误预算消耗率 | 短长窗口同时超出预算 | 适合已有可靠性目标的服务 | 本项目尚无经确认的 SLO 和稳定流量 | 后续扩展 |
| 事件序列规则 | 超时后反复重试仍未收敛 | 可描述业务过程异常 | 需要可靠事件与乱序处理 | 日志和业务遥测成熟后扩展 |

规则负责已知且能明确描述的异常。Statistics 负责相对正常基线的偏离，IF 负责多特征组合异常。三者分工应清楚，避免把动态基线也塞入首版规则引擎。

## 3 实现技术选型对比

以下成本和适配性是基于本仓库需求的设计判断，不是性能测试或产品排名。

| 方案 | 指标时序能力 | 日志和业务证据 | 评分与三算法融合 | 生命周期与运维 | 项目适配结论 |
|---|---|---|---|---|---|
| A Python 中直接写 if/else | 自行处理窗口与有效性 | 容易接入 | 容易定制 | 规则散落后难审查、调参与回放 | 适合验证单条规则，不宜成为最终组织方式 |
| B Python 声明式规则 | 窗口语义和状态需自行实现 | 易统一特征与证据 | 最方便接入同一检测流水线 | 需做配置校验、持久化和重启恢复 | 推荐作为规则计算核心 |
| C Prometheus alerting rules 加可选 Alertmanager | PromQL、持续触发和时序处理成熟 | 非指标证据需适配 | 仍需 Python 转换和融合 | 原生告警成熟，通知层可独立部署 | 纯指标监控很合适；单独使用不能完成本项目全部检测职责 |
| D Prometheus recording rules 加 Python 声明式规则 | 复用已有聚合，Python 管判定 | Python 统一接日志和业务特征 | 同一结果协议，便于回放对比 | 每条逻辑规则需指定唯一状态负责人 | **推荐总体方案** |
| E Grafana Alerting | 支持受支持后端数据源的查询与表达式 | 取决于数据源和接入方式 | 项目融合算法仍需独立实现 | 可配置 No Data/Error 与通知；增加一套管理入口 | 已有 Grafana 的团队可选，本仓库暂不增加 |
| F Drools | 强项为事实匹配、议程和规则推理 | 可表达复杂事实关系 | 需与 Python 平台适配 | 引入 Java 规则运行与会话管理 | 当前阈值与窗口需求不足以抵消集成成本 |
| G Flink CEP | 强项为事件流模式、时限和事件时间 | 适合复杂事件序列 | 仍需定义项目分数 | 增加流处理作业、状态和数据源管理 | 未来出现大规模乱序事件模式需求时再评估 |

Prometheus 的 recording rules 用于预计算并保存时序结果；alerting rules 根据 PromQL 条件维护 pending/firing，并可设置 `for` 和 `keep_firing_for`。`keep_firing_for` 是条件不再满足后的保持时间，不能直接等同于“另一个恢复阈值”。[Recording rules](https://prometheus.io/docs/prometheus/latest/configuration/recording_rules/)、[Alerting rules](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)

Alertmanager 接收已有告警，负责去重、分组、路由、静默与抑制，不执行本项目的 PromQL 特征计算或异常评分。当前仅需控制台和 Vue 展示，可以先用本地持久告警闭环，出现通知需求时再接入。[Alertmanager 官方说明](https://prometheus.io/docs/alerting/latest/alertmanager/)

Grafana-managed rules 可组合受支持后端数据源的查询，具有 No Data 与 Error 的处理策略；这些能力不会自动完成本项目的模型训练、评分融合和实验标注。[Grafana 告警规则](https://grafana.com/docs/grafana/latest/alerting/fundamentals/alert-rules/)、[No Data 与 Error](https://grafana.com/docs/grafana/latest/alerting/fundamentals/alert-rule-evaluation/nodata-and-error-states/)

Drools 的事实、工作内存和议程适合复杂规则推理；Flink CEP 面向事件流模式匹配。六个服务每 15 秒处理一批窗口特征，当前首先需要可靠的时间与数据质量语义，没有证据表明需要上述运行体系。[Drools 规则引擎](https://docs.drools.org/latest/drools-docs/drools/rule-engine/index.html)、[Flink CEP](https://nightlies.apache.org/flink/flink-docs-stable/docs/libs/cep/)

### 3.1 Python 自研与通用规则库

| 选择 | 能提供什么 | 仍需自行解决什么 | 建议 |
|---|---|---|---|
| 固定算子解释 JSON/YAML | 指标白名单、比较、all/any、阈值和持续时间 | 代码本身、校验、窗口、状态与存储 | 首版采用，限制表达能力以便验证 |
| business-rules | JSON 条件与动作的规则表达 | 时间窗、缺失、新鲜度、评分、生命周期 | 出现复杂规则编辑需求时再做原型验证 |
| durable_rules | 事实、事件、前向链推理和状态图 | 监控窗口语义、分数、持久告警协议与回放一致性 | 当前收益有限，暂不作为核心依赖 |

库的能力参考 [business-rules 官方仓库](https://github.com/venmo/business-rules) 和 [durable_rules 官方说明](https://github.com/jruizgit/rules/blob/master/docs/py/README.txt)。这里不对它们的当前维护活跃度、性能或 Python 版本兼容性作未验证结论。

首版配置优先选择 JSON：标准库即可解析，适合后续 API 校验。YAML 便于手工写注释，也可作为作者格式；若增加 YAML 支持，应使用安全加载并归一成同一内部结构。无论哪种格式，都禁止用 `eval` 执行任意字符串，禁止在规则动作中运行 Shell、访问业务数据库或修改订单支付状态。

### 3.2 推荐方案的职责划分

| 组件 | 负责 | 边界 |
|---|---|---|
| Prometheus | 抓取、窗口速率、直方图分位数、特征聚合 | 不承载实验标签和业务补偿逻辑 |
| Python 采集适配层 | 对齐时间、检查六服务完整性、保留质量信息 | 查询失败不能包装成业务指标零值 |
| Python 规则执行器 | 条件计算、分数、解释、持续触发和恢复 | 每条逻辑规则只有这一处权威状态 |
| SQLite | 规则版本、状态、事件、必要的回放证据 | 只存检测平台数据，不连接六个业务库 |
| Flask 与 Vue | 查询、展示、人工处理状态 | Flask worker 不重复启动调度器 |
| 后续关联器 | 合并事件、排序排查候选、关联日志/Trace | 时间相邻本身不证明故障因果 |

保留现有 `BusinessServiceUnavailable` 供 Prometheus 运维查看。Phase 3.2 的 Python 规则直接读取 `up{job="business"}` 及其原始抓取时间，独立判断持续时长。Phase 2 的指标快照继续使用 `business:up`。若将来统一通知，先定义来源映射与去重策略，再接入 Alertmanager。[已实现的规则](DETECTION_DESIGN.md#第一条可用性规则)

## 4 总体架构与模块设计

```mermaid
flowchart LR
    S[六个 Spring Boot 业务服务] --> P[Prometheus 抓取与记录规则]
    S --> L[JSON 日志增量消费 后续]
    P --> F[特征快照与质量检查]
    L --> F
    C[版本化规则配置] --> R[Python 规则判定]
    F --> R
    F --> M[Statistics 与 IF 后续]
    R --> A[模式决策与告警状态机]
    M --> A
    A --> D[(SQLite 状态与事件)]
    D --> API[Flask 监控 API]
    API --> UI[Vue 监控页面]
    A --> O[控制台事件]
```

建议模块如下，均为待实现组织方式：

| 模块 | 输入和输出 | 可独立验证的职责 |
|---|---|---|
| `collectors/prometheus.py` | Prometheus 响应 → 带时间与来源的特征 | 超时、重复序列、缺失、单位 |
| `features/quality.py` | 特征 → 每字段有效性与原因 | 陈旧、预热、样本不足、NaN |
| `rules/config.py` | 配置 → 校验后的不可变规则集 | ID 唯一、算子白名单、阈值顺序 |
| `rules/evaluator.py` | 规则和快照 → 条件、原始分数、解释 | 无网络和数据库依赖的纯函数 |
| `rules/state.py` | 上一状态和判定 → 下一状态、事件 | 时间边界、缺失、恢复、重复输入 |
| `storage/sqlite.py` | 状态和事件 → 原子持久化 | 唯一约束、重启、事务失败 |
| `worker.py` | 固定节奏执行一次流水线 | 单执行者、查询预算、积压处理 |
| `api/` | 已持久化结果 → API | 筛选、分页、人工状态与权限 |

首版独立启动一个检测 worker。Flask 仅处理 API 请求；开发 reload、多 worker 部署都不能增加规则执行者。若运行两次 worker，应通过进程锁或数据库租约拒绝第二个活跃实例，并以唯一键作为最终防重复措施。

每轮按统一时刻批量查询，沿用现有一次选择器读取多指标的做法；质量辅助查询也采用相同求值时刻。不要为每条规则分别访问 Prometheus。查询超时预算应短于 15 秒周期，失败有限重试，避免任务无限堆积。

## 5 数据与时间语义

### 5.1 输入字段

现有字段继续保留：`availability`、`request_rate`、`errors_5xx_per_second`、`error_rate`、`avg_latency_seconds`、`p95_latency_seconds`、`cpu_usage`、`jvm_memory_ratio` 和 `is_missing`。

| 拟补充字段 | 用途 | 注意事项 |
|---|---|---|
| `evaluation_time_utc` | 本轮判定采用的有效样本时刻 | 与调度/查询时间分开，不等于原始抓取时间 |
| `record_sample_time_utc` | recording rule 样本时间 | 每字段保留，识别重复或滞后的结果 |
| `source_scrape_time_utc` | 源目标最近一次抓取时间 | 记录规则刚计算过不代表源数据新鲜；结合原始 `up` 等源系列核查 |
| `window_start/end` | 明确两分钟窗口 | HTTP 窗口特征采用同一 `(t-120s, t]`；up、CPU、heap 当前为时点样本，另存 sample_time，不伪装成窗口均值 |
| `request_count_estimate` | 比例与 P95 的最低样本门槛 | Prometheus counter 增量估计，不宣称精确事件条数 |
| `error_count_estimate` | 高错误率的绝对错误量门槛 | 只用于触发门槛，恢复不要求仍有错误 |
| `scrape_coverage`、`window_ready` | 排除冷启动和过度缺样 | 同时检查采样次数、覆盖跨度、缺口，不能只看一次 `up=1` |
| `quality_reason` | 解释为何不能判断 | 按字段和规则记录，不能只给整条快照一个布尔值 |
| `rule_set_version`、`feature_schema_version` | 可复现与兼容性 | 实验与告警均保存 |

当前快照代码读取 Prometheus 返回值的数值部分，尚未保留样本时间。不能用现有 `timeUtc` 代替新鲜度证明。

### 5.2 关键指标计算

以下为拟补充的 PromQL 表达式，需与现有过滤和质量检查一起验证。现有业务 HTTP 指标已排除管理探针；实现时仍需检查分子分母使用同一请求集合。

```promql
# 两分钟请求数估计：先对各 counter 求 increase，再按服务求和
sum by (service_name) (
  increase(http_server_requests_seconds_count{job="business"}[2m])
)

# 两分钟 5xx 数估计；无 5xx 系列的补零须有健康请求系列作依据
sum by (service_name) (
  increase(http_server_requests_seconds_count{job="business",status=~"5.."}[2m])
)
```

`increase` 会处理 counter 重置并对窗口外推，结果可能为小数。它适合作为流量门槛的估计；精确请求计数需要完整、去重后的请求事件。先 `rate/increase` 后聚合，避免实例重启的重置被聚合掩盖。[Prometheus 查询函数](https://prometheus.io/docs/prometheus/latest/querying/functions/)

P95 沿用已有 `_bucket` 聚合和 `histogram_quantile`，内部单位为秒。它是基于桶的估计：需要真实 histogram、足够请求和覆盖阈值附近的桶边界；不能把各实例 P95 简单平均，也不能把平均延迟写成 P95。[Histogram 与 Summary](https://prometheus.io/docs/practices/histograms/)

### 5.3 时间窗与连续触发

初始采用抓取 15 秒、检测 15 秒、HTTP 窗口 120 秒。为减少“Python 查询早于记录规则完成”的情况，可让 worker 查询稍早的周期，例如 `floor(now/15s)*15s - 15s`，并将这段等待计入检测延迟。

查询时间只是读取上界，不能保证 recording rule 恰好在这一时刻求值。新增请求量、错误量与已有 HTTP 特征应放入同一记录规则组，使用返回的实际 `record_sample_time_utc` 作为共同 `window_end` 和规则判定时刻；若必须直接查询辅助表达式，应在该实际时间查询。发现同组所需特征的时间不一致，应重试或标记不可评价，不能把不同窗口的请求数和错误比例拼接。时点型 CPU、heap、up 则保留自己的源样本时间并做新鲜度检查。

“持续 60 秒”定义为：从首个有效超阈值观测时间起，后续应有的有效观测均满足条件，直到时间差达到 60 秒。15 秒节奏下，通常需要 `t=0、15、30、45、60` 五次观测。四次命中只有 45 秒跨度。

两分钟窗口每 15 秒移动，彼此高度重叠。五次命中不能解释成五个独立样本，也不能认为覆盖了十分钟的独立证据。重复样本时间不推进状态，乱序样本不回写在线状态；缺失一个应有周期或超过约定时间容差则中断连续性。

初始质量参数可从源样本最大年龄 45 秒、两分钟采样覆盖率至少 75%、窗口覆盖跨度至少 90 秒开始验证。覆盖率按本应到达的抓取点定义，并检查实际缺口；新近重启且窗口未预热时标记 `WARMING_UP`。可用性规则直接使用新鲜 `up`，不等待 HTTP 两分钟预热。

### 5.4 缺失处理矩阵

| 场景 | 规则处理 | 页面与告警解释 |
|---|---|---|
| `up=1` 且无请求 | QPS 可为 0；错误比例和 P95 不评价 | `NO_TRAFFIC`，不是高延迟也不是错误率为零的证据 |
| 请求太少 | 比例/P95 返回不可评价 | `INSUFFICIENT_DATA`，CPU/可用性规则仍可工作 |
| 新鲜 `up=0` | 评价抓取失败规则；业务指标无效 | “目标抓取失败，检查服务或采集网络” |
| 查询成功但预期服务没有系列 | 独立记录目标缺失 | `TARGET_MISSING`，不直接判断进程宕机 |
| Prometheus 连接超时或错误 | 整轮采集失败，业务规则不推进 | 一条平台采集故障，避免生成六条服务宕机 |
| 样本过期或重复 | 不推进触发和恢复计时 | `STALE` 或无新观测 |
| NaN、Inf、非法范围 | 无效输入；不要无声裁剪为正常值 | `INVALID_VALUE`，保留诊断原因 |
| 只有 histogram 缺失 | 延迟规则不可评价 | `MISSING_HISTOGRAM`，不使 CPU 等规则失效 |
| 已在告警时数据中断 | 保留未恢复事实，清空恢复计时 | 显示“仍未确认恢复，观测中断” |

按任务书，特征预处理可保留前值或窗口均值填补及缺失标记。规则判断应读取真实观测有效性；填充值不得推进连续超阈值或恢复计时。模型可按其已验证的预处理使用填补值，但必须记录填补来源和数据质量。

## 6 首版规则清单与阈值

以下数值是用于启动验证的候选参数，不能当作通用行业标准或本项目已测最优值。`T` 是进入阈值，`L` 是恢复阈值，`U` 是评分达到 1 的参考上界。

| 规则 | 进入条件 | 持续时间 | 恢复条件 | 前提与解释 |
|---|---|---|---|---|
| `TARGET_SCRAPE_FAILED` | 新鲜 availability = 0 | 30 秒 | availability = 1 持续 30 秒 | 不需要业务请求；严重的是观测到抓取失败，根因待查 |
| `HTTP_5XX_HIGH` | error_rate > 0.05，错误量估计 ≥ 3 | 60 秒 | error_rate ≤ 0.02 持续 120 秒 | 请求量估计 ≥ 50；U=0.20；恢复时仍要求足够请求，允许错误数为 0 |
| `HTTP_P95_HIGH` | P95 > 1.0 秒 | 60 秒 | P95 ≤ 0.7 秒持续 120 秒 | 请求量估计 ≥ 50，histogram 有效；U=3.0 秒 |
| `PROCESS_CPU_HIGH` | cpu_usage > 0.85 | 120 秒 | cpu_usage ≤ 0.70 持续 120 秒 | 不依赖请求数；U=0.95；解释为进程 CPU 压力 |
| `JVM_HEAP_HIGH` | jvm_memory_ratio > 0.85 | 180 秒 | 比例 ≤ 0.75 持续 180 秒 | 堆上限有效；U=0.95；单次高水位不证明泄漏 |
| `COLLECTOR_QUERY_FAILED` | Prometheus 查询失败 | 30 秒 | 查询持续成功 30 秒 | 平台级采集故障，与六服务异常分开 |
| `TARGET_DATA_MISSING` | 查询成功但配置中的目标持续无系列 | 60 秒 | 目标新鲜系列恢复 30 秒 | 先检查目标配置、采集状态与预热 |

CPU 和堆规则初始级别为 warning，抓取失败为 critical；5xx/P95 初始 warning，持续达到更严重程度且伴随请求影响时可升级。级别表示处理优先级，异常分数表示规则偏离程度，两者不必机械一一对应。

上表延迟是 HTTP 请求耗时，不是订单从创建到最终完成的业务耗时。Payment 的 PROCESSING 可以是合法模拟延迟，Order 返回 202 也可能表示安全的异步恢复；这些不能凭 HTTP 成功/延迟规则推断为支付失败。

### 6.1 六个服务如何使用同一规则模板

| 服务 | 首版重点 | 后续可以增加的专属信号 |
|---|---|---|
| User | 登录接口 P95、5xx、资源压力 | 认证失败单独归类，不混入系统 5xx |
| Product | 查询 P95、5xx | 热点路由的延迟与流量分布 |
| Inventory | 预留/确认/释放的 HTTP 错误与延迟 | 超期未收敛预留、人工关注；缺货/版本冲突另归业务拒绝 |
| Cart | 查询及结算快照的延迟、5xx | Product 依赖错误的结构化证据 |
| Order | 创建/支付/查询的延迟与 5xx | 对账、补偿、库存确认积压及最老任务年龄 |
| Payment | 内部支付接口延迟、5xx | 超过计划完成时间的 PROCESSING 积压 |

先共享规则结构，服务级阈值通过配置覆盖。根据每个服务在正常低、中、高负载下的分布与业务可接受延迟选定阈值，不凭服务名称任意指定六组数字。当前聚合粒度是服务级，告警中的受影响接口应为 unknown 或带证据的候选；需要接口级判断时，再增加低基数路由模板维度。

### 6.2 低流量策略

两分钟只有 6 次请求时，一次失败就是约 16.7%，但证据强度与 100 次请求中的持续高错误率不同。默认最低 50 次请求的规则会返回样本不足；不能通过把门槛悄悄降到 1 来制造“成功告警”。

实验应按服务实际到达的请求量安排负载，尤其 Payment 的内部请求量可能远少于 Product。可选方案是扩大到 5 分钟窗口或另设“低流量重复失败”规则，但需要单独版本、单独评价延迟与误报。为了演示而使用较低门槛时，应在页面和实验记录中标明实验配置，不能混作默认效果。

### 6.3 日志与业务规则的后续范围

去重后的 `DB_CONNECTION_FAILURE`、`TIMEOUT` 可形成补充规则。先确定统计单位是请求失败、调用尝试还是异常事件，避免一个失败在请求日志、异常栈和下游日志中被计三次。没有可靠请求分母时，输出“超时事件数”，不要伪装成“超时率”。

业务类信号由拥有数据的服务暴露有界聚合指标或结构化事件。检测平台不跨库扫描订单、支付和库存，不因发现异常自动释放库存。`UNKNOWN` 只是 Order 的远程观察不确定；Payment 的合法持久状态为 PROCESSING/SUCCESS/FAILED/CLOSED，计划内 FAILED 也不是系统 5xx。

Order 已有“持久恢复任务超过 5 分钟标记人工关注”的架构约定，可优先复用其语义设计指标；该时长不能直接套到等待用户付款的订单。支付的计划完成时间与订单 15 分钟支付截止时间也应分开。[业务状态机](ARCHITECTURE.md)、[接口契约](API_CONTRACT.md)

## 7 配置与输出设计

### 7.1 配置示例

下面 JSON 仅描述拟定规则格式，不是现有可执行配置。采用结构化比较，不接受任意 Python 或 PromQL 字符串。PromQL 映射保存在受控采集层。

```json
{
  "schema_version": 1,
  "rule_id": "HTTP_5XX_HIGH",
  "rule_version": 1,
  "enabled": true,
  "scope": {"kind": "service", "services": ["order-service"]},
  "feature": "error_rate",
  "window_seconds": 120,
  "trigger": {"operator": "gt", "value": 0.05, "for_seconds": 60},
  "recovery": {"operator": "le", "value": 0.02, "for_seconds": 120},
  "quality": {
    "require_availability": 1,
    "min_request_count_estimate": 50,
    "min_scrape_coverage": 0.75,
    "max_source_age_seconds": 45
  },
  "entry_guards": [
    {"feature": "error_count_estimate", "operator": "ge", "value": 3}
  ],
  "score": {"kind": "piecewise_linear", "upper": 0.20},
  "severity": "warning",
  "missing_policy": "hold_open_reset_timers",
  "runbook_key": "http_5xx"
}
```

配置加载检查：服务与字段必须在白名单；ID 和版本不可重复；单位必须匹配；持续时间非负并符合求值节奏；门槛范围合法；all/any 嵌套深度和条件数受限；未知字段拒绝。按 `score.kind` 分支校验：`piecewise_linear` 的数值上升型规则要求 `L < T < U`；`boolean` 规则使用独立触发与恢复谓词，不要求这三个数值。限制 all/any 时采用三值逻辑：unknown 不能隐式转成 false 或 true；例如 `all(true, unknown)=unknown`。

初版通过文件管理规则，不急于提供在线编辑器。新配置先完整解析、校验，再原子替换；失败保留旧规则并记录配置错误。阈值、窗口或规则条件变更生成新版本，重置 pending 计时；旧事件以“规则版本替换”结束其跟踪关系，不伪报自然恢复，并关联新版本事件。

### 7.2 结果字段

| 类别 | 建议字段 | 用途 |
|---|---|---|
| 身份 | environment、service、rule_id、rule_version | 明确哪条规则在判断哪个对象 |
| 时间 | window_start/end、first_breach_at、fired_at、last_seen_at、recovered_at | 分开故障观察、进入告警和恢复时间 |
| 判定 | evaluation_status、condition_matched、rule_state、quality_reason | 不可评价与正常明确分开 |
| 分数 | raw_score、eligible_score、score_at_open、score_version | 区分单次偏离与满足时间条件后的可告警分数 |
| 证据 | observed_value、unit、threshold、recovery_threshold、sample_count、source_time | 可以复核原因 |
| 建议 | explanation、runbook_key、evidence_refs | 展示检查建议与脱敏日志/Trace 引用 |
| 融合 | mode、available_detectors、weights、final_score、model_versions | 解释最终入队依据 |
| 处理 | detection_state、workflow_status、acknowledged_at | 自动检测和人工处理互不覆盖 |

解释示例为：“order-service 两分钟 HTTP 5xx 比例为 12%，请求量估计 120、5xx 量估计 14.4；持续超过 5% 达 60 秒；数据新鲜且覆盖合格。建议检查相关 5xx 日志和下游依赖。”这些数字只是说明格式的假设样例，不是本项目观测结果。

## 8 告警状态与持久化

### 8.1 状态转移

```mermaid
stateDiagram-v2
    [*] --> NORMAL
    NORMAL --> PENDING: 有效观测满足触发条件
    PENDING --> FIRING: 连续满足达到触发时长
    PENDING --> NORMAL: 条件不再满足
    FIRING --> RECOVERING: 有效观测满足恢复条件
    RECOVERING --> NORMAL: 连续恢复达到恢复时长
    RECOVERING --> FIRING: 恢复条件不再满足
```

数据质量作为正交状态 `VALID / NO_TRAFFIC / INSUFFICIENT_DATA / STALE / ERROR` 等保存，不强行挤入同一状态枚举。

- NORMAL 或 PENDING 遇到不可评价数据：清空 pending，保持“不能判断”，不产生正常结论。
- FIRING 遇到不可评价数据：保留原告警，标记数据中断。
- RECOVERING 遇到不可评价数据：返回 FIRING，清空恢复计时。
- 已在 FIRING 且 `L < x ≤ T`：保持告警，不新开事件，也不恢复。
- 新数据恢复后重新满足完整恢复条件，才记录 `recovered_at`。

服务停止导致请求不再出现，不能据此关闭已有高延迟事件；恢复后一直无业务请求，也只能显示尚无法验证延迟恢复。关闭策略如需超时归档，应另设“未确认恢复归档”原因，不能算真实恢复。

检测恢复与人工“处理中/已解决”分开存储。人工标记已解决不会使仍然 FIRING 的检测变正常；自动恢复也不抹去人工处理记录。

### 8.2 去重与重启恢复

稳定指纹建议为 `(environment, service, rule_id, scope_key)`；当前值、分数、日志消息和时间不放进指纹。每次新异常生成 episode ID，持续期间只更新同一事件，恢复后再发生才生成新 episode。

同一 `(environment, service, rule_id, rule_version, scope_key, evaluation_time)` 只能生效一次；各规则自己的版本号不能单独充当规则身份。即使查询时间不同，也要按输入样本时间阻止同一观测重复推进。规则状态推进与事件写入放在同一个 SQLite 事务里；不能先修改内存状态再假定数据库一定成功。

重启读取持久状态：正在告警的事件保留；pending 或 recovering 只有在中间观测完整可回放时才延续，否则重新计时。未知停机区间不能算进持续触发，也不能算恢复时长。短缺口可从 Prometheus 历史数据补读，但按原时间回放并保存实际发现时间，不把重启后的发现伪装成实时发现。

### 8.3 SQLite 表设计提案

| 表 | 主要内容 | 约束与保留策略 |
|---|---|---|
| `rule_versions` | 规则 JSON、配置哈希、生效时间、评分版本 | 内容版本不可原地覆盖 |
| `rule_states` | 当前状态、计时起点、最后求值时间、活动 episode | 唯一对象和规则版本；事务更新 |
| `feature_windows` | 特征、质量、时间、schema 版本、可选实验 runId | 六服务窗口唯一；滚动保留，实验按需导出 |
| `alerts` | episode、分数、优先级、检测状态、人工状态与原因 | 活跃事件防重复；原始证据不可被展示更新抹去 |
| `incidents`、`incident_alerts` | 关联事件与成员、关联理由 | 后续关联层实现，不替代原始告警 |
| `delivery_outbox` | 需输出的事件及投递状态 | 接通知时再加入；至少一次投递按 event_id 去重 |

六服务每 15 秒一条特征窗口，理论上每天 `6 × 86400 / 15 = 34560` 条。若每条窗口为 10 个规则分别保存完整副本，会变成每天 345600 条判定记录。优先共享特征窗口，只长期保存状态变化、异常证据和实验所需数据；这些是容量计数，不是存储性能结论。

SQLite 可考虑 WAL、短事务、有限 busy timeout 和定期 checkpoint；WAL 允许读写并发，但仍只有一个写者，同一数据库不应跨机器放在网络文件系统上。运行版本和恢复路径在实施时验证。[SQLite WAL](https://www.sqlite.org/wal.html)

本提案不创建这些表。实施前应更新 [DATA_MODEL](DATA_MODEL.md)；若增加监控 API 字段或状态，再更新 [API_CONTRACT](API_CONTRACT.md) 并做 `contract-review`。

## 9 分数与三算法融合

### 9.1 规则分数

将一个数值较大表示异常的指标记为 x，恢复阈值为 L，进入阈值为 T，评分饱和上界为 U，且 `L < T < U`。候选映射如下：

```text
x ≤ L       : raw_score = 0
L < x ≤ T   : raw_score = 0.7 × (x-L)/(T-L)
x > T       : raw_score = 0.7 + 0.3 × min((x-T)/(U-T), 1)
```

因此 x 恰好等于 T 时分数为 0.7，不满足严格 `> 0.7`；超过 T 才有资格进一步检查持续时间和样本门槛。该分数表示规则偏离程度，不是故障概率。L/T/U 及映射版本需要在验证集上校准。

`raw_score` 保存单次偏离。只有有效输入、进入门槛和持续时间全部满足，才能生成用于开告警的 `eligible_score`；等待期间不把一次尖峰直接送入融合告警。不可评价的结果为 null；有效但未满足开告警条件的贡献为 0，并保留 PENDING 等解释。

可用性等布尔规则不套用 L/T/U 插值：有效且满足异常谓词时原始分数为 1，明确不满足时为 0，无法评价时为 null；达到自身持续时间后才取得可告警分数。采集器故障和目标缺失属于观测质量事件，单独分类，不混作业务请求异常或六服务同时宕机。

服务规则分数 `S_rule` 在可评价规则的 eligible_score 中取最大值，同时保存各规则明细。没有任何规则可评价时为 null；部分规则可评价时同时展示覆盖情况，`S_rule=0` 不能被展示成“所有规则都健康”。不直接累加 P95、平均延迟、错误日志等相关信号，避免重复计算同一故障。

进入 FIRING 后，以第 8 节的恢复状态机管理既有事件，保留 `score_at_open` 和最新原始分数。不能因为最新融合分数暂时降到 0.7 以下就绕过恢复时长关闭事件。

### 9.2 运行模式

| 模式 | 何时使用 | 最终分数与入队行为 |
|---|---|---|
| `RULES_ONLY` | 首版或模型尚未可用 | `S_final = S_rule`；严格 > 0.7 才开告警 |
| `FULL_FUSION` | 三检测器输入与模型有效，且完成独立校准 | 示例 `0.4*S_rule + 0.2*S_stat + 0.4*S_if`，权重仍须验证 |
| `DEGRADED_RULES` | 完整模式运行中统计或 IF 失效，规则仍可用 | 显式退回规则分数，记录原因和模式，单独统计效果 |
| `UNAVAILABLE` | 规则也无足够证据 | 分数 null，产生观测质量事件，不伪装正常 |

现有 0.4/0.2/0.4 只是 [DETECTION_DESIGN](DETECTION_DESIGN.md) 的初始示例。若把缺失的 Statistics 和 IF 当成零分，规则满分的融合结果只有 0.4，永远不会超过 0.7。首版必须显式采用 RULES_ONLY，不能沿用这种错误缺省。

完整融合中，单个明确规则也可能被平均稀释。为此建议保留少量独立强规则通道：如持续且新鲜的目标抓取失败，或平台采集器持续不可达，满足自身状态机后输出 `decision_score=1`，记录 `decision_source=hard_rule`，仍满足严格 >0.7。该通道证明的是具体观测故障，不能把抓取失败写成已经确定的进程宕机原因。

高 CPU 不默认进入强规则通道；高 5xx 等是否加入，需要事先配置并验证。模式切换、强规则和融合输出按指纹关联到同一事件，避免重复告警。统计与 IF 的时序平滑策略应在后续融合合同中单独冻结，不能不加区分地再套一层同长度 `for`。

## 10 告警关联与解释边界

首版先合并同一服务同一规则的持续告警；跨规则事件按相同服务与时间交集关联，保留成员告警。下一步再使用真实依赖边和 Trace 进行跨服务关联。

例如 Payment 延迟与 Order 超时可以关联到一个事件，并把 Payment 列为优先排查候选，前提是存在对应调用关系、重叠时间和可核实的日志或 Trace。仅凭两个服务同一时刻出现异常，不能认定 Payment 是根因；共享数据库异常也可能同时影响多个服务。

当前服务级记录规则不能自动给出精确受影响接口。后续可以查询原始低基数路由指标或日志定位，页面应区分“已证实接口”和“候选接口”。traceId、orderId、userId 等仅作为受控证据引用，不成为 Prometheus 标签。

解释必须明确事实与建议：事实写“CPU 连续超阈值且 P95 同时升高”，建议写“检查热点线程与下游等待”；不要写“确定 CPU 导致超时”。告警不执行重启、库存释放、支付关闭或数据库修复。

## 11 验证与选型实验

### 11.1 先验证语义正确性

| 测试层 | 必须覆盖的场景 | 预期 |
|---|---|---|
| 纯函数 | 等于/略高于阈值、单位、NaN/Inf、缺失 | 严格边界与明确不可评价原因 |
| 时间状态 | 59/60 秒、重复时间、乱序、漏一轮、数据中断、恢复滞回 | 不重复推进，不误报恢复 |
| 低流量 | 无请求、少请求、一次 5xx、足够请求且无 5xx | 三种情形不能混同 |
| PromQL | counter 重置、无 5xx 系列、抓取失败、stale、histogram 缺失 | 特征语义与 Python 一致 |
| 持久化 | 状态和事件事务、写入失败、重启、并发启动 worker | 无重复 episode，不丢未恢复事件 |
| 评分 | 0.7、0.700001、规则独占、算法缺失、强规则、模式切换 | 规则独占不会被 0.4 权重锁死 |
| 业务边界 | 401/403、库存 409、合法 202、计划内 FAILED/PROCESSING | 不误标为系统 5xx 或支付失败 |

Prometheus 的规则测试可用 `promtool test rules`，构造普通、缺失与 stale 序列验证表达式和时间边界。合成数据证明逻辑语义，不能当作真实检测效果。[官方规则测试说明](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)

### 11.2 故障实验设计

沿用 [TEST_PLAN](TEST_PLAN.md) 的 24 次候选安排：接口延迟、5xx、数据库连接故障、CPU 高、服务不可用、内部依赖超时，共 6 类，每类 4 次；目标分布覆盖多个服务。另安排正常低/中/高负载和负载突变对照。24 次应分配到调参与最终测试批次，不能全部用于调参后再宣称测试集效果；样本有限时逐类报告实际分母。

故障仅在本地隔离测试中执行，显式启用、鉴权或网络受限、有时间上限并可恢复。实际执行时使用 `fault-experiment` 技能，记录 runId、注入类型、目标、强度、起止时间、负载、规则版本、首次告警和恢复证据。

不需要为技术对比部署所有候选系统。优先复用同一批保存的真实特征数据做离线回放：

| 对照组 | 目的 |
|---|---|
| 单点阈值 | 检查简单基线的误报和延迟 |
| 阈值加样本门槛 | 衡量低流量保护的收益与漏检代价 |
| 加持续时间与恢复阈值 | 衡量去抖和恢复稳定性 |
| 推荐 Python 规则实现 | 验证解释、持久化、回放和缺失处理 |
| 等价 Prometheus 规则 | 对能够等价表达的指标规则核对条件与触发时间 |
| 后续三算法融合 | 对照规则独占、统计独占、IF 独占与融合 |

相同指标算法与阈值不会因为换用 Drools 或 Python 自动获得更高准确率。引擎对比考察表达能力、正确性、部署成本和可维护性；检测算法对比考察实际效果。对于双阈值恢复等不能直接等价的配置，应写明语义差异，不能把时间参数不一致造成的差异归因于引擎性能。

### 11.3 评价口径

| 指标 | 定义与注意事项 |
|---|---|
| Precision | 真正匹配故障的告警事件数 / 全部告警事件数；这是任务书“准确率”的口径 |
| Recall | 被发现的注入事件数 / 全部有效注入事件数 |
| 发现延迟 | 首个匹配告警实际生成时间减注入开始时间；仅对检出事件统计，漏检单列 |
| 正常窗口误报率 | 正常且可评价的 service-window 中误报窗口数 / 正常且可评价窗口数 |
| 误报事件频率 | 正常运行每服务小时的误报事件数，补充窗口指标 |
| 可评价覆盖率 | 可评价窗口数 / 应评价窗口数；避免靠大量样本不足得到表面低误报 |
| 稳定性 | 每次故障生成的重复事件数、恢复后反复开关次数、重启后重复告警数 |
| 运行开销 | 实测单轮耗时、Prometheus 查询次数、worker CPU/内存与存储增长 |

实验前冻结故障与告警的匹配窗口、受影响服务范围、允许的恢复尾部时间、去重与一对一事件匹配策略。两分钟重叠窗口不能当作独立统计样本；按注入批次或时间段隔离正常训练、调参和测试，避免相邻窗口泄漏。

HTTP 故障发现延迟受到窗口混合、抓取节奏、记录规则求值、worker 对齐和 `for` 共同影响。可概括为“指标越过门槛所需时间 + 调度等待 + 持续确认 + 写入展示时间”，不能承诺检测周期 15 秒就一定在 15 秒内告警。最终报告给出实测值，不预填准确率或延迟成绩。

## 12 实施顺序与范围

| 小任务 | 交付物 | 完成条件 |
|---|---|---|
| 1 单规则语义核心 | availability 的纯函数、状态转移、受控时间测试 | 重复/乱序不推进，持续触发准确，缺失不恢复 |
| 2 输入质量补齐 | 样本时间、源新鲜度、请求量估计、覆盖率 | 快照与 PromQL 单测；真实六服务读取验证 |
| 3 五类核心业务观测规则 | 可用性、5xx、P95、CPU、heap 配置与解释 | 边界与低流量测试，RULES_ONLY 分数正确 |
| 4 持久闭环 | 独立 worker、SQLite 状态/事件、控制台 | 真重启、事务失败与重复执行验证 |
| 5 监控接口与页面 | 规则详情、质量状态、告警筛选与处理 | API 合同测试、Vue lint/build、浏览器流程 |
| 6 日志证据与融合 | 日志去重、Statistics/IF 模式、关联 | 防泄漏、模式失效、实验回放与真实注入 |

各任务按仓库要求单独更新 TASK_LOG。遥测扩展同步 [OBSERVABILITY](OBSERVABILITY.md) 和 [DETECTION_DESIGN](DETECTION_DESIGN.md)；实际新增状态、API 或表结构前更新 ARCHITECTURE/API_CONTRACT/DATA_MODEL，使用 `contract-review`。代码完成后使用 `verify-change` 做范围验证。

首版不扩展业务服务数量，不改变订单/支付/库存状态机，不引入跨库读取。推荐方案复用已有 Prometheus，后续 Flask worker 和 SQLite 属既定独立检测平台。Alertmanager、Grafana 和流处理系统只有在出现明确需求后再单独评估。

当前最小下一任务是第 1 项：实现 availability 规则的纯函数和状态转移。先把“数据是否可信、何时开始告警、何时确认恢复”做准确，再扩展阈值数量。

## 13 方案交付与验证记录

本次交付为设计文档，不修改业务代码、Prometheus 活跃配置、API 合同或数据库。文中的候选阈值、配置示例、表结构、公式与实验分组是后续实施依据，不是已运行结果。

本次核对了最新任务书正文、现有需求与设计、Prometheus 配置、Python 快照及相关测试，并查阅上述官方技术资料。新增文档的本地链接、JSON 配置语法和评分边界通过文档校验；实际命令和结果记录在 [TASK_LOG](TASK_LOG.md)。未运行 Maven、pytest、Vue 构建、Compose、故障注入或性能实验，因为本次没有实现改动。

主要待验证项是服务实际负载下的阈值与最小请求量、源样本新鲜度采集方式、窗口缺口策略、SQLite 重启恢复和完整融合校准。官方资料用于确认工具能力，不替代这些项目实验。
