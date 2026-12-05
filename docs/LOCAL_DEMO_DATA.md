# 本地演示数据维护

本功能用于用户明确授权的本机测试数据重建。具体手机号、密码、BCrypt hash、商品导入回执及数据库备份均放在 ignored `.local/`，不写入版本库。不通过 HTTP 暴露清库或导入控制。

## 身份与运行配置

本地导入用户 `id=username`，普通账号采用11位中国大陆手机号格式（不含 `+86`），管理员采用账号名。手机号仅作为合成登录标识，不验证号码归属、不发送短信。普通公开注册仍生成 UUID，仍要求10–72个 UTF-8 字节的密码。

仅本机 `.env` 同时配置 `SPRING_PROFILES_ACTIVE=local` 与 `LOCAL_DEMO_PASSWORDS_ENABLED=true` 时，登录和管理员初始化允许6–72字节。默认关闭，未启用 local/test profile 时拒绝开启。数据库仍只保存 BCrypt。用户身份在 JWT/User/Cart 链路兼容账号 ID，商品和订单仍要求 UUID，数据库无 DDL 变更。

重建后需要重启所有六个服务加载新的共享身份校验。IDEA 的 Local 配置仍读取根 `.env`；前端仍按 [FRONTEND](FRONTEND.md) 使用 Node24 启动。浏览器退出旧账号后重新登录。

## 清单与两阶段执行

清单放在 `.local/demo-seed/manifest.json`，包含 admin、50条 users、requiredPhone、仅供本机登录验证的 password，以及50条 products。每个用户含 id/username/passwordHash；每个商品含 name/description/unitPrice/currency/status/initialQty。手机号、用户名、商品名均检查唯一性，账号与密码具体值不在本说明中复制。

先只读检查配置、清单和现有各库表数量：

```powershell
python scripts/reset-local-demo.py --manifest .local/demo-seed/manifest.json
```

**只有用户明确同意同时清理关联交易记录后**，停止全部六个业务服务（包括非默认端口的实例），再执行：

```powershell
python scripts/reset-local-demo.py --manifest .local/demo-seed/manifest.json --apply --reset-transactions
```

脚本要求本机 `ms_user/ms_product/ms_inventory/ms_cart/ms_order/ms_payment`，拒绝默认8081–8086仍有服务监听。先逐库执行 mysqldump 保存到唯一 `.local/backups/demo-reset-*`，所有备份成功且表计数未变化后，再逐库事务清理业务数据及旧幂等记录；保留 Flyway 历史、表结构、数据库和账号权限，最后写入1名管理员与50名用户。

六库不是一个原子事务。失败时保留备份和 `reset-evidence.json` 中的已确认/结果未知 schema 清单，停止处理；不自动重试、恢复或声称全部回滚。恢复需先检查证据再单独操作，备份恢复演练不由脚本默认执行。

确认本地 `.env` 管理员初始化配置与新清单一致后，启动最新六服务，通过真实管理员 API 创建商品及库存：

```powershell
python scripts/populate-local-demo.py --manifest .local/demo-seed/manifest.json
```

该阶段通过 Product 创建50条完整商品，通过 Inventory 初始化50条库存，保留正常 INITIAL 台账和幂等回执；不会直接写 Product/Inventory 表。每次写入前把原请求/幂等键保存到本地清单，响应商品 ID 回填；中断后使用同一清单重放，不能擅改已固定的原请求。脚本检查全部商品、库存初始数量/版本，并逐一验证全部51个账号的登录与身份匹配。发生真实交易后初始库存校验将不再成立，不能把此脚本当作覆盖库存工具。

## 验证入口

```powershell
python -m unittest discover -s scripts -p "test_*local_demo.py"
python scripts/test-frontend.py --node D:/Tools/Runtimes/Node/nvm/v24.9.0/node.exe --demo-manifest .local/demo-seed/manifest.json
```

浏览器验收使用真实六 JVM/现有 MySQL，运行前先停止其他业务实例。专用场景验证账号型身份、短密码登录、注册限制、商品→购物车→下单→付款/取消，以及手机号 ID 的管理员状态操作。它会产生真实测试订单和改变库存；需要纯净的最终演示数据时，应在同次已授权重建范围内再次执行两阶段初始化，保留最初原库备份，清除清单里上一轮生成的 id/_populate 字段后生成新的初始化意图。

实际执行数字和未验证范围以 [TASK_LOG](TASK_LOG.md) 对应日期记录为准，脚本存在不代表已经执行成功。
