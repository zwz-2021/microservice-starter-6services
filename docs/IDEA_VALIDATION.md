# 用 IDEA 启动和验收 User / Product

本机开发数据库、JWT、.env和两个IDEA运行配置已准备好，最新资源清单见 [LOCAL_DEVELOPMENT](LOCAL_DEVELOPMENT.md)。本机3306/MySQL8.0.44与先前隔离MySQL8.4.6均有原生两JAR的实际验证记录；IDEA界面的点击启动仍由你复核，不能把JAR验证说成IDEA界面已经执行。

## 1. 先正确导入 Maven / JDK

本地 `.idea/misc.xml` 的Project SDK名称仍为22；生成的两个Run配置明确指定JDK21，但Project SDK/Maven JDK也应统一21。根pom已在MavenProjectsManager登记；模块若未显示，执行Reload。

1. IDEA打开仓库根 `pom.xml`，选择以项目方式打开；已打开工程时，右键根pom，选择 **Add as Maven Project**，在Maven窗口Reload。
2. File → Project Structure → Project，SDK选择本机 `D:/JDK/JDK21`，language level 21；模块SDK继承项目。
3. Settings → Build, Execution, Deployment → Build Tools → Maven，Maven home选择Wrapper；Maven Runner JRE和Importing JDK也设21。界面标签因版本而异。
4. 导入后Maven应显示 `business-services` 父工程和 `service-support`、`user-service`、`product-service`；只有后两个有启动类，support不是业务服务。
5. 在IDEA Terminal运行 `$env:JAVA_HOME='D:/JDK/JDK21'`，再运行 `./mvnw.cmd -B -ntp verify`；或Maven窗口根工程Lifecycle → verify。11个测试通过，并分别打包两个JAR。

参考：[JetBrains Application运行配置](https://www.jetbrains.com/help/idea/run-debug-configuration-java-application.html)、[Maven配置](https://www.jetbrains.com/help/idea/run-debug-configuration-maven.html)。

## 2. 直接使用已经准备好的开发数据库和密钥

数据库为你指定的 **127.0.0.1:3306/MySQL8.0.44**，已创建ms_user/ms_product及user_app/user_migrate/product_app/product_migrate，V1/V2和表已实际迁移。无需再initialize、bootstrap、创建数据库或复制.env；不要重置已有开发库。旧smoke实例及下载工具已删除，不能使用旧随机端口/13306或旧.local/tools路径。

根`.env`已从.env.example生成并填入独立随机密码、内部caller凭据与JWT绝对路径。JWT私钥/公钥位于`.local/development/jwt/private.pem`和`public.pem`，RSA3072、PKCS#8/X.509格式。User本地管理员为local_admin，密码见.env的ADMIN_PASSWORD；root密码不在任何项目配置中。

## 3. 使用两个独立 Application 配置

已生成`.idea/runConfigurations/UserService_Local.xml`和`ProductService_Local.xml`（均ignored），Run下拉选择 **user-service Local** / **product-service Local**分别运行。内含各自过滤后的环境变量和JDK21，不用手工填密码。未出现时Reload/重新打开工程；以下表格供核对或手工重建，不要求Spring Boot专用配置。

| 配置项 | User | Product |
|---|---|---|
| Name | user-service Local | product-service Local |
| Main class | local.ms.user.UserApplication | local.ms.product.ProductApplication |
| Use classpath of module | user-service | product-service |
| JRE | JDK21 | JDK21 |
| Working directory | 仓库根目录 | 仓库根目录 |
| VM options | -Duser.timezone=UTC | -Duser.timezone=UTC |
| PORT | 8081 | 8082 |

若模块名称带父工程前缀，选择包含相应main类的模块。Windows命令过长可选择Shorten command line → @argFiles。

Environment variables已经填好；若手工重建，可从.env逐项填入。不要把实际密码写进VM options/Program arguments或共享配置。

| 变量 | User需要 | Product需要 |
|---|---|---|
| USER_DB_URL、USER_DB_USER、USER_DB_PASSWORD | 是 | 否 |
| USER_MIGRATION_USER、USER_MIGRATION_PASSWORD | 是 | 否 |
| PRODUCT_DB_URL、PRODUCT_DB_USER、PRODUCT_DB_PASSWORD | 否 | 是 |
| PRODUCT_MIGRATION_USER、PRODUCT_MIGRATION_PASSWORD | 否 | 是 |
| JWT_PUBLIC_KEY_PATH、JWT_KID | 是 | 是，与User一致 |
| JWT_PRIVATE_KEY_PATH | 是 | 否 |
| ADMIN_USERNAME、ADMIN_PASSWORD | 首次管理员初始化 | 否 |
| ORDER_SERVICE_TOKEN | 可选内部接口 | 可选内部接口 |
| CART_SERVICE_TOKEN、INVENTORY_SERVICE_TOKEN | 否 | 可选内部接口 |

注意：Terminal环境不会修改已经运行的IDEA主进程，根.env也不会被Spring自动加载。本次Run配置已复制各自所需变量；日后修改.env要同步Run配置。不要给两个服务共用PORT或给Product分发User私钥/账号。

分别点击Run，正常可见两个独立Run窗口及Tomcat started on port 8081/8082。浏览器访问：

- http://127.0.0.1:8081/actuator/health → `{"status":"UP"}`。
- http://127.0.0.1:8082/actuator/health → `{"status":"UP"}`。
- http://127.0.0.1:8082/api/products → 分页JSON，初次items为空是正常情况。

没有首页、Swagger或业务前端；访问 `/` 不是验收方法。健康UP仅证明启动，不等于业务通过。

## 4. 在IDEA可视化运行HTTP正反用例

若当前IDEA具备HTTP Client，打开 `scripts/idea-two-services.http`，选择local环境。`scripts/http-client.private.env.json`已自动生成且ignored，管理员信息与.env一致，不需要再复制或覆盖。仅在全新环境手工重建时参考以下结构：

```json
{
  "local": {
    "adminUsername": "填写初始化的管理员用户名",
    "adminPassword": "填写初始化的管理员密码"
  }
}
```

选择local环境，从01按顺序运行或Run All Requests。文件每次注册新普通用户，自动传递JWT/商品ID，并用client.test断言预期状态。19个请求覆盖健康、注册、重复注册、登录/密码错误、本人鉴权、商品读取/创建、同键重放/冲突、USER越权、下架、版本冲突和缺少幂等键；IDEA响应面板能看JSON，Tests面板能看通过/失败。401/403/409是这些负例的**预期正确结果**，要看断言是否通过。

首次运行11会保存ON_SALE商品，15会下架并改价40.00；17应仍能查询详情，18应查不到上架列表。可先运行到12，浏览器查列表看到商品，再运行其余请求观察下架。重新从03开始会生成新数据，勿向正式库运行。

没有HTTP Client时，可用已有Postman/Apifox照抄请求，或在IDEA Terminal运行已实际验收过的Python smoke；不需要安装监控前端。此HTTP文件是本次新增手工复核入口，尚未通过IDEA界面实际执行，不能把预写断言当成新的通过记录。

参考：[JetBrains HTTP Client](https://www.jetbrains.com/help/idea/http-client-in-product-code-editor.html)、[响应断言/变量API](https://www.jetbrains.com/help/idea/http-client-reference.html)。

## 5. 数据库与独立性可视化检查

在IDEA Database工具或已有Navicat中，为user_app和product_app各建一个连接，host127.0.0.1、port3306、各自密码与Schema。当前users仅有local_admin，商品/幂等表为空；执行HTTP复核后再观察新增行、BCrypt哈希及商品状态/版本。迁移历史已各有V1/V2。不要编辑业务表代替接口操作。

保留用户token后停User，仅Product窗口继续运行，公开目录仍可查询，未过期ADMIN JWT仍可管理商品。再停Product，单独启动User，注册/登录/me应正常。重启两服务，再执行请求17（保留HTTP Client的demoProductId）应仍能查询40.00的OFF_SALE商品。这里验证两个独立进程和持久化。

## 6. 常见错误

| 现象 | 优先检查 |
|---|---|
| 找不到主类/包或support依赖 | 根pom是否作为Maven导入并Reload；模块classpath是否正确 |
| SDK 22不存在、release21错误 | Project SDK / Maven Importer / Runner / 两个Run JRE全部切21 |
| Could not resolve placeholder | 环境变量没有填到当前Run配置；Terminal env不等于Run env |
| Access denied / Unknown database | 开发MySQL端口、四账号密码、bootstrap和独立Schema |
| JWT key file not found / mismatch | 公私钥绝对路径、格式和配对；Product公钥与User相同 |
| 8081/8082被占用 | 是否又启动了同一个服务；停止自己重复实例，不杀未知进程 |
| Flyway checksum mismatch | 核对是否连到当前ms_user/ms_product；旧错误smoke库已清理，不自动repair/reset未知库 |
| 商品管理403 | 是否用普通USER token；ADMIN必须通过本地初始化创建 |
| 已签发token过期401 | 重新执行对应登录请求，再继续后续请求 |
