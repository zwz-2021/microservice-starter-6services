# Phase 3.7 云端首轮验收

请继续本仓库 Phase 3.7，先完成一项小任务：验证当前云端 VM 能实际运行六服务短采，并给出正式长采是否具备条件的证据。

先读 AGENTS.md、docs/TASK_LOG.md 最后一节、docs/CODEX_CLOUD.md、docs/SIX_SERVICE_ONE_DAY.md，以及 docs/ROADMAP.md 的 Phase 3.7。使用仓库中的 verify-change 技能。不要依据本机历史路径推断云端已有数据、镜像、凭据或活动模型。

1. 核对实际分支和提交、JDK 21、Python 3.13.13 及全部锁定 IF 依赖。先运行 scripts/codex-cloud-check.py；缺依赖时用 scripts/codex-cloud-setup.sh 安装，不擅自降级版本。
2. 按 docs/CODEX_CLOUD.md 在当前 VM 使用 Unix socket Docker、独立 Compose 项目、云端新生成凭据和新镜像。检查镜像架构、磁盘、资源、Linux UID 65532 的日志写入权限。禁止连接本机历史数据库或重置任何持久卷。
3. 运行检测端及采集器 pytest，执行一个全新目录的 --phase-scale 0.01 短采。观察真实建档订单 PAID / 支付 SUCCESS、六服务 HTTP 和日志对账、封包重放、六服务 BLOCKED 与 rules_only。正常短采不足训练门槛是预期结果；不能拿短采或组件测试宣称正式发布完成。
4. 记录实际命令、退出码、耗时、跳过项、短采证据位置和存储体积。结束后核实本次进程/容器已停且卷和原始证据保留。更新 docs/TASK_LOG.md 和简短验收记录。
5. 明确 18 小时以上连续运行与证据持久化/导出的可用性是否已确认。准备下一次正式批次的全新目录、预冻结计划和启动命令，但本轮不启动正式长采；不压缩时间、不降低 256/100/100 个独立 120 秒块的门槛、不拼接过期数据。

后续正式验收还需要逐服务影子准入、发布/拒绝，以及有仍有效 previous 版本的真实成功回滚。第一次 promote 没有 previous 时的 NO_PREVIOUS_MODEL 只算拒绝证据。保留独立 test，不用测试集选阈值；无有效模型时保持 rules_only。未形成完整真实证据前，不勾选 Phase 3.7。

本轮不修改业务 API、Schema、交易状态机或模型准入契约；如确有兼容性问题，先报告并限定下一项修复。不得提交/推送/合并、上传原始数据或配置额外付费基础设施，除非用户另行授权。
