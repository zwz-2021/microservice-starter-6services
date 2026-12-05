# 需求说明与验收追踪矩阵

六业务服务核心及独立业务 Web 前端已实现，见[后端复核](validation/backend-review-2026-11-02.md)和[业务前端验收](validation/frontend-2026-11-03.md)。Phase 2 已验证六服务指标、JSON 日志和跨服务 Trace，并完成日志增量消费、断点恢复与轮转验收。检测模型、异常监控 Vue 页面及完整部署交付属于后续阶段。见[可观测性实测](validation/observability-2026-11-06.md)、[日志采集验收](validation/log-collector-2026-11-29.md)和[路线图](ROADMAP.md)。

## 来源与优先级

1. 最新任务书：[微服务异常检测系统(2).docx](<reference/微服务异常检测系统(2).docx>)。
2. 用户明确约束：[六服务要求](reference/requirement-update-six-services.md)及 AGENTS.md：恰好六个真实、独立运行、有业务逻辑和独立数据所有权的 Spring Boot 服务，名称为 user/product/inventory/cart/order/payment。
3. 本项目设计：API、状态机、部署、测试等工程选择，见 ARCHITECTURE、API_CONTRACT、DATA_MODEL、DECISIONS。具体实现与已运行范围以 ROADMAP、TASK_LOG 及分阶段 validation 为准。
4. 旧 `(1).docx` 仅用于版本比较；旧四服务启动方案失效。

原文建议 **6–10 个模拟微服务**，没有指定六个电商服务的名称，也没有要求真实支付、购物车或库存业务。六个真实业务服务是用户选择，Gateway、数据库、监控组件、Flask 检测平台和 Vue 页面均不计入六个。

## 两版任务书核对

2026-10-11 直接读取两版 DOCX 的 `word/document.xml`，按文档顺序抽取并拼接段落文本；各有 19 个非空段落。段落定位 P001–P019 是此次抽取编号，不是页码。全文逐段比较见 [版本核对记录](reference/phase0-source-comparison.md)。正文确认只有 P014 数量建议和 P016 分工措辞两处差异。未声称附件、样式、修订元数据相同；现有提取副本仅用于辅助检索。已移除旧需求草案中“未获得新版全文”的过时声明。

## 追踪矩阵

“相同”指两版该段落文本相同；下表给出要求及验收目标，实际完成证据见 ROADMAP、TASK_LOG 与 validation，不能把目标当作通过。保持既有 R/U/D 编号，便于后续引用。

| ID | 最新来源与版本差异 | 要求 | 设计位置 | 最低验收证据 |
|---|---|---|---|---|
| R-00 | §4(5) P014：3 → 6–10 模拟服务 | 单机部署建议，Compose 或简单 Python 环境 | ARCHITECTURE；ENV_SETUP | 六业务容器/进程实际独立启动，不能用基础设施凑数 |
| R-01 | §4(1) P009，相同 | 实时指标及新增日志采集 | OBSERVABILITY | Prometheus 查询、日志增量和轮转证据 |
| R-02 | P009，相同 | 统一时间、去重、错误映射、前值/窗口均值填补并保留缺失标记 | OBSERVABILITY；DETECTION_DESIGN | 时区、重复、缺失处理单测 |
| R-03 | §4(2) P010，相同 | 规则检测高错误率、长延迟、资源不足 | DETECTION_DESIGN | 标注故障与规则单测 |
| R-04 | P010，相同 | 滑动窗口统计基线 | DETECTION_DESIGN | 基线及故障污染防护单测 |
| R-05 | P010，相同 | Isolation Forest 请求量/延迟/错误率/CPU 特征 | DETECTION_DESIGN | 模型文件、特征顺序与评分验证 |
| R-06 | P010，相同 | 三方法归一到 [0,1]，严格 >0.7 入告警队列 | DETECTION_DESIGN | 0.7 边界、分数方向、融合测试 |
| R-07 | §4(3) P011，相同 | 同服务/相邻调用链告警按窗口关联；开始时间、接口、日志、检查建议和优先节点 | ARCHITECTURE；DETECTION_DESIGN | 实际事件、依据和定位结果 |
| R-08 | §4(4) P012，相同 | 总览/列表/详情；服务、级别、时间过滤；近一小时异常点；处理中/已解决 | ROADMAP Phase 4 | 浏览器流程、筛选和持久化状态 |
| R-09 | §3 P007 与 P014，相同技术条款 | SQLite 结果存储；Compose 建议 | DATA_MODEL；ARCHITECTURE | SQLite 重启持久化、部署记录 |
| R-10 | P014，除数量外相同 | 每天用最近一天正常数据更新模型，在线仅特征与预测 | DETECTION_DESIGN | 训练窗口、模型版本、正常筛选、回滚证据 |
| R-11 | §5 P018，相同 | 20–30 次注入；准确率、召回率、平均延迟、误报率，记录类型/发现/定位 | TEST_PLAN | 真实标注与分组结果；原文“准确率”按告警正确比例即 Precision |
| R-12 | §3 P007，相同 | 涉及 ELK/EFK、Prometheus、SQLite、Compose、PyTorch/TensorFlow | DECISIONS ADR-003 | 核心技术落实；ELK/EFK 和深度学习是否评分强制待确认，不能默认为已豁免 |
| R-13 | P013，相同 | 完整采集到展示流程；异常控制台提示，邮件接口为可选 | ROADMAP Phase 3–4 | 控制台与页面实际告警；邮件未启用，不发送邮件 |
| R-14 | P016 措辞变化；P019 相同 | 延迟、报错、CPU 故障；超时/错误率/资源/调用链异常与初步定位 | TEST_PLAN | 有界可恢复本地注入，记录相关服务与窗口 |
| U-01 | 用户明确要求 | 恰好六个真实业务服务，各有意义 API、持久化和独立进程 | ARCHITECTURE；DATA_MODEL | 六服务逐个独立 HTTP、重启持久化、权限隔离证据 |
| D-01 | 工程设计，名称受用户约束 | 六项数据边界、仅 HTTP 跨服务 | ARCHITECTURE | SQL 权限反例、实际依赖调用 |
| D-02 | 工程设计 | 登录→浏览→购物车→订单快照→预留→支付→确认/释放→查询 | API_CONTRACT；ARCHITECTURE | TEST_PLAN B-E2E 和失败矩阵 |
| D-03 | 工程设计 | 批量库存原子性、幂等、未知支付对账、持久补偿 | 三份核心设计文档 | 并发、丢响应、崩溃恢复、迟到请求验证 |
| D-04 | 工程设计，可选追踪增强 | OTel/Jaeger 真实调用链；不得制造六服务同 Trace | OBSERVABILITY | 真实经过的服务 Span |
| D-05 | 工程设计/安全约束 | 默认关闭、鉴权或网络受限、本地有界可恢复注入 | TEST_PLAN | 开关、授权、持续时间与恢复检查 |

## 验收边界

六个 Controller 不能替代六个服务；同一 MySQL 实例允许六个 Schema，但禁止跨 Schema SQL/外键。所有测试、指标和实验结果须实测。首版不处理真实资金、退款、发货、生产级多活、Kubernetes、MQ 或深度模型；其中深度学习是否需补充演示仍待课程评分口径确认。首版使用 Vue 监控 UI；业务 UI 可后续建设，本阶段不创建前端。

实验事件级 F1、Top-1/Top-3 为工程补充指标，不归因于任务书。任务书没有给定告警延迟数值或准确率目标，不捏造通过阈值；Phase 4 开始前由评价协议记录目标。
