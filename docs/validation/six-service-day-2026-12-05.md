# Phase 3.7 六服务日更与单日采集准备验收

## 已实现与未完成

本轮将 Product 四维 IF 原型扩展为六服务独立日更候选，并增加可信本地模型注册、归档影子准入、原子切换/回滚和只预测的连续入口。成功发布、拒绝及回滚由受控测试验证。**真实六服务的完整 18 小时采集与发布尚未执行，Phase 3.7 保持未完成。**

12 月 6 日正式目录 `.local/phase37-six-20261206` 已完成准备和协议冻结，未启动。负载预分配为拟合 9.5 小时、校准 4 小时、发布验证 4 小时、独立测试 0.5 小时。维持每服务 256/100/100 块和原质量门槛，12 月 4 日 Product 数据不混入最近一天训练。[正式运行说明](../SIX_SERVICE_ONE_DAY.md)

## 实际测试

以下从仓库根目录执行，使用已锁定的 CPython 环境。最终完整测试在代码审查修复后运行。

```powershell
$py = '.local/phase36-if-env/Scripts/python.exe'
& $py -B -m pip check
& $py -B -m pytest -p no:cacheprovider -q detection-platform scripts/test_capture_six_service_day.py scripts/test_run_six_service_day.py
```

依赖检查无冲突，exit 0；**320 项通过，73.15 秒，exit 0**。覆盖旧 Product 兼容、六服务隔离、成熟/24 小时边界、角色防重分配、样本缺口、跨角色支持、烟测禁止训练发布、模型损坏/跨服务/过期、完整版本原子切换失败、拒绝保留旧版、回滚不延寿、最终测试不参与准入，以及同窗活动/影子评分、低流量/陈旧源/冷启动。

审查修复了查询延迟与来源延迟相加可能把实际 80 秒旧源当作新鲜源的问题：现在同时检查实际评分时刻距源时间不超过 45 秒。采集器增加停止文件，当前完整帧写完后才停止；运行器在日志采集停止后补一次同步，防止尾段漏计。另拒绝在采集中封包。上述边界均有专项测试。

## 真实短采

```powershell
& $py -B scripts/run-six-service-day.py prepare --run-dir .local/phase37-six-smoke-20261205
& $py -B scripts/run-six-service-day.py run --run-dir .local/phase37-six-smoke-20261205 --phase-scale 0.01
& $py -B detection-platform/feature_batch.py replay .local/phase37-six-smoke-20261205/sealed
& $py -B detection-platform/if_stream.py .local/phase37-six-smoke-20261205/frames.jsonl --registry .local/phase37-six-smoke-20261205/registry --replay
```

四项均 exit 0。Compose 配置检查验证独立卷、恰好六业务服务和三项既有基础设施、全部宿主端口仅绑定 127.0.0.1。新项目未复用或重置历史数据库。真实建档交易经现有业务 API 完成，Order 为 PAID、Payment 为 SUCCESS。

负载实测时间为北京时间 **18:07:08.019432–18:17:56.150792**，约 10 分 48 秒。15 个片段全部成功，**6,810 次 GET/200**，每个服务 1,135 次。逐服务、逐路由、逐片段与 SQLite 请求完成日志精确对账，15/15 片段一致。建档交易和认证刷新不混入这些只读请求数。[实际标签](../../.local/phase37-six-smoke-20261205/labels.json) · [逐段对账](../../.local/phase37-six-smoke-20261205/reconciliation.json) · [真实支付实体](../../.local/phase37-six-smoke-20261205/fixture.json)

特征归档保留 **44 轮、264 个服务窗**；平台故障、查询缺口、规则记录缺口和重复记录均为 0。每服务 34 个正常候选，共 204；Order 有 35 个有效四维窗，其余每服务 34 个，额外有效窗未因四维完整就自动获得正常标签。启动、未标注和跨角色边界仍剔除。重放摘要与封包一致。[原始证据摘要](../../.local/phase37-six-smoke-20261205/capture-summary.json) · [封存清单](../../.local/phase37-six-smoke-20261205/sealed/manifest.json)

| 服务 | 拟合非重叠块 | 校准块 | 发布验证块 | 独立测试块 | 日更结果 |
|---|---:|---:|---:|---:|---|
| user-service | 2 | 1 | 1 | 0 | BLOCKED |
| product-service | 2 | 1 | 1 | 0 | BLOCKED |
| inventory-service | 2 | 1 | 1 | 0 | BLOCKED |
| cart-service | 2 | 1 | 1 | 0 | BLOCKED |
| order-service | 2 | 1 | 1 | 0 | BLOCKED |
| payment-service | 2 | 1 | 1 | 0 | BLOCKED |

各服务分别缺 254/99/99 块，另无合格独立测试窗；`SMOKE_ONLY_CAPTURE` 也独立阻止候选训练。没有生成或发布模型。IF 回放输出 264 个窗口、0 个活动/影子分数，原因是没有活动模型，模式为 rules_only；不产生正式告警。[完整日更缺口](../../.local/phase37-six-smoke-20261205/daily-result.json)

监督流程于北京时间 **18:21:01** 完成，九个专属容器均已退出，三个负载/采集子进程均不存在，数据卷和证据保留。[停止状态](../../.local/phase37-six-smoke-20261205/run-state.json)

这次短采进程在审查修复前启动，因此其负载名仍是速率字符串，结束使用旧停止方式；封包已确认 44 帧完整，没有尾帧损坏。最终代码和正式冻结协议使用 low/medium/high 以及停止文件。正式长时路径的 JWT 刷新、优雅停止由受控测试覆盖，本轮 10.8 分钟真实采集没有跨越 15 分钟 JWT 有效期，不声称已实测全天运行。

## 正式批次准备

```powershell
& $py -B scripts/run-six-service-day.py prepare --run-dir .local/phase37-six-20261206
& $py -B scripts/capture-six-service-day.py --run-dir .local/phase37-six-20261206 --plan-only
& $py -B scripts/run-six-service-day.py status --run-dir .local/phase37-six-20261206
```

均 exit 0。计划时长 64,800 秒；状态为 `prepared=true, planned=true, started=false`。预检固定六个已有镜像 ID，业务端口 36801–36806，Prometheus 36890，Jaeger 36886，均为回环。准备不创建运行中的正式容器。[准备结果](../../.local/phase37-six-20261206/preflight.json) · [冻结协议](../../.local/phase37-six-20261206/protocol.json)

## 影响和限制

业务 HTTP、鉴权、六 Schema 所有权、Flyway 迁移及订单/库存/支付状态机不变；日志/告警 SQLite schema 不变。新增本地模型元数据、版本目录和实验协议字段；基本 Compose 文件不变，仅每次生成的本地覆盖为 Payment 开放带认证的回环查询端口。不新增基础设施。

没有执行 Maven、Vue 或故障注入：本轮未修改 Java/Vue，也未评测检出率。连续负载以查询为主，不能代表所有业务工况。320 项测试证明代码边界，短采证明六服务采集链路；它们不证明真实日更发布条件已满足。下一小任务为在 12 月 6 日执行正式批次，逐服务核对缺口与影子准入结果，再记录真实发布/拒绝/回滚证据。
