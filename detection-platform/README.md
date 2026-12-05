# 检测端测试环境

规则、采集和统计回放使用 Python 标准库。六服务 IF 模型的训练、重载与评分使用同一组锁定的科学计算依赖；原 Product 默认调用保持兼容。测试使用 CPython 3.13.13。[Python 版本](.python-version) · [IF 依赖](requirements-if.txt) · [pytest 依赖与 wheel SHA-256](requirements-test.txt)

在已安装指定 CPython 的机器上，从仓库根目录运行以下 PowerShell 命令。每次执行都在 `.local` 下创建独立环境。

```powershell
$expected = (Get-Content -Raw detection-platform/.python-version).Trim()
$actual = python -c "import platform; print(platform.python_implementation(), platform.python_version())"
if ($actual -ne "CPython $expected") { throw "Expected CPython $expected, found $actual" }
$testEnv = Join-Path .local ("detection-tests-" + [guid]::NewGuid().ToString("N"))
python -m venv $testEnv
$testPython = Join-Path $testEnv Scripts/python.exe
& $testPython -m pip --isolated install --only-binary=:all: -r detection-platform/requirements-if.txt
& $testPython -m pip --isolated install --require-hashes --only-binary=:all: -r detection-platform/requirements-test.txt
& $testPython -m pip check
& $testPython -m pytest -q detection-platform
```

## 运行规则告警

从仓库根目录执行，首次使用空的检测结果库。

```powershell
python detection-platform/rule_replay.py experiments/samples/phase34-startup-20261129t114313z --db .local/rule-demo/alerts.sqlite
```

这个真实启动批次会输出同一 Product 事件的开启和恢复。再次运行时汇总仍为 114 个服务窗口，新增开启和恢复均为 0。持续读取采集文件、查询证据和故障重试的命令见[运行说明](../docs/OBSERVABILITY.md#规则告警与回放)。

## 比较 P95 滑动基线

```powershell
python detection-platform/stat_replay.py experiments/samples/phase35-product-20261129t120429z --service product-service
```

去掉 `--service product-service` 可回放六个独立服务序列。每一行同时给出当前值、Median/MAD 与 Z-Score 的历史中心、尺度和分数；缺项带有原因。保存逐窗结果和回放已标注故障的命令见[统计回放说明](../docs/OBSERVABILITY.md#滑动统计基线回放)。

## Product 离线 Isolation Forest

从仓库根目录使用上面创建的环境，指定一个新的输出目录。训练只读取本地归档。默认计划为 [Product 切分清单](../experiments/product-if-split.json)。

```powershell
$out = Join-Path .local ("product-if-" + [guid]::NewGuid().ToString("N"))
& $testPython detection-platform/product_if_train.py --output $out
& $testPython -m pytest -q detection-platform/test_product_if_data.py detection-platform/test_product_if_model.py detection-platform/test_product_if_train.py
```

每个输出目录包含四份文件。

| 文件 | 内容 |
|---|---|
| `split-plan.json` | 本次训练使用的批次、角色、UTC 边界、启动排除区间与来源校验和 |
| `model.joblib` | 本地训练的 200 棵孤立树和校准锚点 |
| `model.json` | 服务、四维顺序与单位、超参数、种子、依赖、校准、拟合范围和模型 SHA-256 |
| `report.json` | 逐窗支持区间、负载、准入或剔除原因、所选向量、留出集原始及校准分数、发布覆盖缺口 |

重载本机可信工件可调用 `product_if_model.load_model(directory)`，再以 `model.score(vectors)` 返回两列分数。原始 `score_samples` 越低越异常，独立校准后的分数越高越异常。发布验证与独立测试均使用已冻结的模型。正常工况的实际覆盖和本轮结果见[离线原型验收](../docs/validation/product-if-2026-11-29.md)。

### 补采 Product 拟合数据并重训

`product_fit_update.py` 接受已封包的正常拟合批次。原切分清单中的角色、边界和来源摘要继续有效。给定 UTC 截止时刻，拟合、校准及发布验证的完整 120 秒支持区间必须在最近 24 小时内，窗口末端至少提前 180 秒，批次审核须已完成。历史独立测试沿用原筛选。各负载的非重叠块数取自同一条时间轴上的选点结果。

从仓库根目录运行。下例对已经停止的采集使用前三个完整阶段的归档与实际审核时刻，仅复核覆盖。多个已封包的拟合批次可重复传入 `--fit-batch`。

```powershell
$run = 'phase36-longfit-20261129t1337z'
$batch = ".local/$run/stopped-snapshot/$run"
$asOf = & $testPython -c "import json,sys; print(json.load(open(sys.argv[1], encoding='utf-8'))['reviewedUtc'])" "$batch/manifest.json"
$work = ".local/$run/stop-coverage"
& $testPython detection-platform/product_fit_update.py --fit-batch $batch --as-of $asOf --workspace $work --check-only
```

`coverage.json` 记录逐角色、逐负载覆盖和距离发布数量门槛的缺口，`update-plan.json` 与 `archive-locations.json` 可定位输入。对未来达到 256 个合格拟合块且可校准、可验证的快照，去掉 `--check-only` 会将重训后的离线候选写入 `candidate/`。以新工作目录运行 `--replay-from $work` 可按同一截止时刻重放。[本次实测覆盖和停止状态](../docs/validation/product-fit-update-2026-11-29.md)

## 六服务按日候选、注册与在线评分

2026-12-05 已实现六服务独立审计、训练、模型注册和连续预测。受控组件测试覆盖成功发布、拒绝和回滚；真实六服务发布须在 12 月 6 日采集后逐项检查。采前协议、独立九容器/新卷、六服务并行负载、停止及封包命令见 [单日采集说明](../docs/SIX_SERVICE_ONE_DAY.md)。缩短运行标为 `qualification=smoke-only`，即使意外凑够块数也由 `SMOKE_ONLY_CAPTURE` 强制阻断候选训练和发布。

`six_service_update.py` 读取已经冻结的四角色切分。对每个服务，拟合/校准/发布验证的完整支持区间必须在更新时点前最近 24 小时内、标签至少成熟 180 秒，且分别有 256/100/100 个非重叠块；独立测试也必须有有效窗。新批次的 `protocolSha256` 和逐负载 `role` 防止采后重分配。某服务失败或不足不会使其他服务共用其数据，返回逐服务缺口。旧 `product_fit_update.py` 的离线原型准入不等同于这里的完整日更门槛。

以下变量代表本次已经封包的运行目录和新的日更输出目录；以 [单日采集说明](../docs/SIX_SERVICE_ONE_DAY.md) 中本次实际路径替换。计划含 `updateAsOfUtc` 时无需 `--as-of`，否则必须提供带时区的真实审核时点。

```powershell
$day = '.local/phase37-six-20261206'
$work = '.local/phase37-six-20261206-update'
& $testPython detection-platform/six_service_update.py --plan "$day/split-plan.json" --locations "$day/archive-locations.json" --workspace $work --check-only
```

`--locations` JSON 的相对路径以该文件所在目录为基准；归档采用 `<根目录>/<runId>/` 布局时，也可替换为 `--samples <根目录>`。审核输出的 `BLOCKED` 表示门槛未满足，不能把命令退出 0 当作训练/发布成功。去掉 `--check-only` 才会对满足条件的服务生成 `<workspace>/<service>/candidate/`；候选仍须独立完成注册与影子审核。

```powershell
$registry = '.local/if-registry'
$service = 'user-service'
$staged = & $testPython detection-platform/if_registry.py --registry $registry --service $service stage "$work/$service/candidate" | ConvertFrom-Json
& $testPython detection-platform/if_registry.py --registry $registry --service $service shadow $staged.version
& $testPython detection-platform/if_registry.py --registry $registry --service $service promote $staged.version
& $testPython detection-platform/if_registry.py --registry $registry --service $service status
# 确有仍有效的上一版本时，才可完成回滚：
& $testPython detection-platform/if_registry.py --registry $registry --service $service rollback
```

注册表默认只加载 `.local` 可信根下的本机自产工件；不同本地路径需显式 `--trusted-root`。版本目录不可变，一个 `active.json` 同时记录活动/上一版本并原子替换。每次发布重算冻结发布验证向量，三个训练角色均需覆盖 `low`/`medium`/`high`，正常发布验证窗的严格 `score > 0.7` 比例须 `<=0.10`。该门槛在真实采集前固定，只是工程筛选条件；最终测试评分不参与准入。旧版有效时对同一输入输出旧版对照。超过实际拟合末窗 48 小时即过期，发布和回滚不会刷新年龄；加载失败、无有效模型或输入缺项时返回 null 分数及 `rules_only`。

```powershell
& $testPython detection-platform/if_stream.py "$day/frames.jsonl" --registry $registry --follow
# 历史证据显式回放，可添加 --shadow SERVICE=VERSION 对同一输入试算：
& $testPython detection-platform/if_stream.py "$day/frames.jsonl" --registry $registry --replay
```

连续评分只构建特征和预测，不训练、不发布、不写告警，输出明确 `emitsAlerts=false`。默认以当前时间检查源和模型新鲜度；`--replay` 使用归档查询时钟。IF 的告警持续性、融合与查询仍待后续实现，原规则告警链路独立保留。

采集入口新增 `feature_capture.py --stop-file <文件>`，停止标记出现后不再启动新轮次，正在执行的轮次完整写入后退出。单日监督脚本使用这个方式保留尾帧，逐分钟以真实日志核对请求结果，成熟后封包；JSONL 观测格式与 SQLite schema 没有变化。
