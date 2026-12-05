# Phase 1-C — order-service + payment-service，实现六服务完整交易闭环
阅读 AGENTS.md、已确认的六服务 API 和数据模型；确认 User/Product/Inventory/Cart 均已通过 Gate 1A/1B。

新增 `order-service` 与 `payment-service`，让整个业务系统达到**六个独立进程**。

- Order：从 Cart 内部接口取得快照，向 Product 查询权威价格/上下架状态，向 Inventory 原子预留库存，持久化订单与明细快照；查询、取消、付款协调。
- Payment：本地模拟支付，持久化交易、支持幂等、防止金额篡改、提供状态查询。
- Order 向 Payment 发起内部 HTTP 请求，并根据明确的结果确认或释放 Inventory 预留；对于超时/UNKNOWN 不得直接当成失败，需预留对账路径。
- 重点覆盖部分失败、重复请求、重复支付、库存不足、并发下单、库存成功预留但订单保存失败的补偿，以及订单创建后的购物车快照一致性。

限制：不接入真实资金；不引入 MQ/Kubernetes；不以 mock 响应或假数据声称跨服务完成；无授权不改其他四个服务契约。

验收：六个独立 Spring Boot 应用/容器各有持久化 Schema，真实 HTTP 调用可完成 注册/登录 -> 商品 -> 购物车 -> 下单 -> 库存预留 -> 模拟支付 -> 订单查询；并验证失败/超时处理。运行并记录真实命令、测试结果、Trace/日志证据，更新 TASK_LOG 后停止。
