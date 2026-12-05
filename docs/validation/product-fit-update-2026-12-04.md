# Phase 3.7 · Product 从 169 块断点恢复

## 恢复时的实测覆盖

12 月 4 日北京时间 12:51:18，对昨日封存的拟合归档核验 SHA-256，再按当时最近 24 小时的完整支持区间重算。169 个不重叠拟合块全部有效，距 256 块还差 87 块。校准为 40 窗、5 块，发布验证为 39 窗、5 块。冻结的独立历史测试仍有 16 窗、2 块。[昨日的封存与逐档对账](product-fit-update-2026-12-03.md#12-月-3-日暂停断点)

12:54:05 的复核显示，旧校准集满足至少两窗的截止时间为 15:58:09.941，早于当时预计的审核时间 15:59:05。为保留独立的校准和发布验证样本，本次选择先刷新留出时段。拟合从 4 请求/秒重做完整阶段。

原项目的回环端口 56802 和 56804 被本机其他进程的出站连接占用。Docker 实际启动时也拒绝绑定这两个端口，实验启动器随即停止部分已启动容器。两次启动尝试均未产生合格的数据阶段。[恢复前的实际门控](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045409z-41b5b4/preflight.json)

## 实际恢复命令

从仓库根目录执行下列命令。备用项目复用本机六服务镜像和停用项目的 MySQL 命名卷，启动前核对该卷的运行中使用者为零。Prometheus 存储、六服务日志、采集 SQLite 和本轮归档均分配到新会话。Product 和 Prometheus 的回环端口分别为 36802 和 36890。[本次会话的运行参数](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/runtime.json)

```powershell
$py = '.local/phase36-if-env/Scripts/python.exe'
$resume = '.local/phase37-product-20261203t0744z/resume-checkpoint/continue_capture.py'
& $py -B -u $resume --start --alternate-stack --refresh-holdouts
```

13:27:28（北京时间）审核并封存 97 帧新留出数据，平台故障帧为 0。校准和发布验证各按 1、2、4 请求/秒完成 240、480、960 次目录读取。六段驱动计数与 Product 完成日志逐段一致，合计 3,360 次 HTTP 200。发布验证从第四段实际起点 13:12:27.611844 开始。校准入选 40 窗、5 块，发布验证入选 39 窗、5 块。独立测试的 16 行与旧切分逐行相同。13:27:33.939744 在新 fit 批次开始完整的 4 请求/秒阶段。[留出审核](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/refreshed-holdout-audit.json)

13:50:33 的首段审核通过，4,800 次 4 请求/秒目录读取均返回 HTTP 200，形成 9 个新的独立块；合计 178 块。到 16:30:34，第 9 段审核完成，旧拟合批仍有效 162 块，新批已有 89 块，合计 251/256。此时昨日窗口开始持续滚出，后续审核均按真实滚动窗口重算。

## 最终拟合与发布缺口

第 26 个完整阶段于北京时间 22:07:37 结束。22:10:37 标签成熟后审核得到 259 个互不重叠的 120 秒拟合块。22:11:15 按实际 UTC 再次判定，259 块均来自今天的新 fit 批次。昨天的 169 块仍可审计，最终时点全部超出 24 小时。模型于 22:11:26 写成离线候选。备用项目 9 个容器及会话进程已退出，22:11:31 会话正常结束。[最终切分与归档位置](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/verified-update/archive-locations.json) · [门控和排除原因](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/verified-update/coverage.json)

实际请求率为完整档内成功请求数除以实测总秒数。26 个阶段共观察到 73,200 个 HTTP 200，全部与 Product 的 SQLite 完成日志逐段吻合。拟合归档回放 2,081 帧，平台故障、查询缺口和记录缺口均为 0。第 27 段在审核结束时中断，仅保留原始证据。

| 目标请求/秒 | 完整 20 分钟阶段 | HTTP 200 | 实际成功请求/秒 | 稳态拟合块 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 9 | 10,800 | 0.999914 | 81 |
| 2 | 8 | 19,200 | 1.999638 | 72 |
| 4 | 9 | 43,200 | 3.999694 | 81 |

稳态共 234 块。切换 1→2、2→4、4→1 分别为 8、8、9 块，共 25 块。对校准、发布验证两组分别计数，1、2、4 三个稳态各 1 块，1→2 和 2→4 各 1 块。[逐批次、负载、实测请求率和重载分数验收](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/candidate-verification.json)

| 角色 | 入选窗口 | 实测不重叠块 | 发布数量门槛 | 尚缺 |
| --- | ---: | ---: | ---: | ---: |
| 拟合 | 259 | 259 | 256 | 0 |
| 校准 | 40 | 5 | 100 | 95 |
| 发布验证 | 39 | 5 | 100 | 95 |
| 冻结独立测试 | 16 | 2 | — | — |

固定种子 42，200 棵树，每棵最多 256 个拟合样本。特征按请求率、P95 秒数、5xx 比例、进程 CPU 比例排列。入选拟合窗的 5xx 比例恒为 0。发布验证 39 窗和独立测试 16 窗的原始分数与校准分数在重载后逐点相同；校准分数严格高于 0.7 的数目分别为 0/39 和 0/16。独立测试的 16 个时间窗和四维向量与原冻结行完全相同。未做故障检出率评测。本轮只生成离线候选，发布仍受两个留出集的数量门槛约束。[模型工件](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/verified-update/candidate/model.joblib) · [随机种子、特征和校准参数](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/verified-update/candidate/model.json) · [逐窗评分报告](../../.local/phase37-product-20261203t0744z/resume-checkpoint/sessions/product-resume-20261204t045711z-93f064/verified-update/candidate/report.json)

模型 SHA-256 为 `0df926cf58b09c6bc8f516d244cad3923e785dfeae6dc6510a35ea33deeb7f9c`，切分计划 SHA-256 为 `dd7cbbf077438e0ce989ade9fdcc5db7778beb8f6127e2f71f03c9371ed0607e`。下列命令在模型生成后执行，exit 0。训练命令和更新时点已记录，可在新目录用冻结切分回放同一更新。

```powershell
$py = '.local/phase36-if-env/Scripts/python.exe'
$cp = '.local/phase37-product-20261203t0744z/resume-checkpoint'
$run = "$cp/sessions/product-resume-20261204t045711z-93f064"
& $py -B "$cp/verify_candidate_coverage.py" "$run/verified-update"
```

另在独立临时目录调用 `replay_update`，使用原审核时刻和封存归档再次训练。模型二进制、模型元数据、切分清单和逐窗报告与本轮交付件逐字节相同。需要重复训练时，在仓库根目录使用同一锁定环境和新的输出目录。

```powershell
$out = Join-Path '.local' ('phase37-replay-' + [guid]::NewGuid().ToString('N'))
& $py -B detection-platform/product_fit_update.py --replay-from "$run/verified-update" --workspace $out
```
