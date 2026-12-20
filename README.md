# MiniGateway · 运营与消费分析

单台主机、一个管理员、最多 5 名成员。运行环境为 Python 3.12，macOS 或 Linux。单进程 SQLite，网关持有数据目录独占锁。不要启用多 worker、自动重载或共享网络磁盘。

## 本次更新

- 管理后台「利润分析」按成员或模型展示实扣收入、API 成本、毛利和毛利率。成员侧「消费分析」展示个人消费趋势、模型占比、日均消费及余额预计可用天数。
- 两个视图均支持近 7 天、本月和近 30 天。按 UTC 请求发起日统计，包含今天。仅汇总有费率快照且已结算的请求，人工核销回计原请求日，未结算款另列。充值、退款不计入服务收入。成本按历史汇率和网关计量或人工核销值折算，需与上游账单核对。无收入时毛利率显示为「—」。
- GET /admin/insights 需要管理员会话，GET /v1/insights 只返回当前成员数据。period 可选 7、month（默认）、30，金额单位为百万分之一元。日均包含无消费日期，预计天数仅按当前可用余额除以日均消费向下取整。
- 新增 launch.py，提供云主机配置预检、首次初始化、启动和显式确认的付费联调。提交源码不会创建云资源或自动请求真实模型。

## Mac 本机演示

解压后在项目目录运行以下命令。初始化只需一次，准备好支持 TOTP 的身份验证器。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python initialize.py
LOCAL_HTTP=1 python -m uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log
```

设置至少 14 位的管理员密码。将终端显示的绑定密钥手动录入身份验证器，不要截图或转发。在下一个 30 秒窗口可再次使用新的动态码。LOCAL_HTTP=1 只能用于本机回环测试。不要对外开放 8000。重启时只需重新激活虚拟环境并运行最后一条命令。

1. 打开 http://127.0.0.1:8000/admin 使用密码和 6 位动态码登录。点击添加成员，记录仅显示一次的网页密码和独立 API 密钥。账号名称就是登录名。
2. 在成员管理里打开钱包与流水，录入一笔模拟充值，例如 10 元，单号 demo-order-001。默认演示模型不实际扣费。测试库与生产库请分开使用。
3. 打开 http://127.0.0.1:8000/ 使用名称和网页密码登录。可在钱包内改密、查余额和最近 100 条流水，在用量概览查看美元成本预算及单价。管理员会话 1 小时，成员 8 小时。公共电脑请分别退出。
4. 登录失败、暂停账号、重置密码、重置 API 密钥为不同事件。暂停或改密会清除成员网页会话，重置 API 密钥保留余额及历史消费，暂停不会中断已发出的上游请求。移除前需结清在途和待核算请求并完成退款。

## 成员使用指南

- 在输入框下方切换模型，查看单价与最近 24 小时的首字延迟。点右上角服务状态可查看最近 7 个 UTC 自然日的请求表现。没有样本时无法判断可用性。首字延迟由网关测量，不含设备到网关的完整网络耗时。
- 点击回答下的用量行查看这次请求的冻结与扣费记录。断线后先查询原编号，已受理的请求不会自动重新提交。已收到的部分文字可保留，未收到的内容无法从网关恢复。编辑或重新生成会创建新请求，可能再次计费。
- 默认仅在当前页面保留对话。点击「仅本页」可选择明文保存到当前浏览器，公共电脑请保持默认设置。再次点击「本机保存」并确认即可清除该账号在此浏览器的已保存记录。导出的 Markdown 文件需另行删除。
- 已包含网页渲染组件。修改 ui/renderer.js 后在 ui 目录运行 npm install 和 npm run build。部署时无需 Node.js。

## 可选模型与客户端配置

默认使用 MODEL。额外模型共用同一个 MESSAGES_URL 和上游密钥。以下为 Compose 的 .env 写法，模型和每百万 Token 的美元价格仅作示例，使用前请按实际费率替换并重建服务容器。

```dotenv
EXTRA_MODELS='{"model-b":{"input_tokens":1,"output_tokens":5}}'
```

缓存读写单价可分别设置 cache_read_input_tokens 和 cache_creation_input_tokens，缺省沿用该模型的输入价。GET /v1/models 返回模型和近期统计。GET /v1/receipts 返回本人最近 50 笔请求，添加 ?nonce=原请求编号 可以查单笔。

仅当客户端无法传入 Idempotency-Key 时才考虑开启 ALLOW_SDK_IDS=1。使用 API 密钥且未传编号时，网关将自动生成新编号，此时客户端重发可能重复扣费。建议关闭客户端自动重试。部分工具调用字段已支持，尚未验证完整 Claude Code 会话。

## 升级旧版

停掉旧服务和自动重启任务，离线备份整个 data 目录（含 WAL 文件）或原 Docker records 卷。在副本上验证再上线。保留原数据路径及 Compose 项目名，先初始化新管理凭据。老 ADMIN_KEY 已停用。启动时自动添加新字段、保留原有密钥和美元使用记录、把在途订单标记为待核算。老成员由管理员逐个重置网页密码，必要时轮换 API 密钥。新钱包初始余额为零，历史费用不补扣。已有客户端需要适配请求编号。

## 云主机与 TLS

需要 Docker Compose v2。先配置域名 A 记录指向主机，确认错误的 AAAA 记录已移除。防火墙仅对公众开放 TCP 80、443，管理用 SSH 单独限制来源。复制示例文件后编辑 DOMAIN 为真实域名，先在演示模式验证。

```sh
cp .env.example .env
chmod 600 .env
docker compose build
docker compose run --rm setup
docker compose up -d
docker compose ps
docker compose logs --tail=30 snapshots
```

Compose 只发布 Caddy 的 80、443，网关仅在项目内部网络接受代理请求，禁止额外暴露端口或接入不可信容器。正式域名由 Caddy 自动申请证书。网关健康检查验证数据库可读，容器进程退出会重启，单纯 unhealthy 不会触发 Docker 自动重启。建议从另一台主机监测 /health、磁盘及最近快照时间。不要执行 docker compose down -v。Docker 环境与本地 Python 使用不同的数据目录。

### 云主机部署助手

在已安装 Python 3.10+、Docker 和支持 --wait 的 Compose v2 的 Linux 主机上运行。先完成上面的域名与防火墙配置。保持单实例，沿用原项目目录和数据卷，升级前备份。下面的助手可以替代上面的手动启动步骤。仅在新安装时执行 init，密钥只在服务器本机设置。不要将 .env、日志或配置展开结果贴到公开仓库。

```sh
# 首次演示，先填写 .env 中的 DOMAIN，清空 MESSAGES_URL 和 MODEL_KEY
python3 launch.py check
python3 launch.py init
python3 launch.py start
```

真实模式应使用独立的生产数据卷。按下节填写真实配置。新生产卷首次启动前需执行 python3 launch.py init --live。已有管理员配置的实例跳过初始化。

```sh
python3 launch.py check --live
python3 launch.py start --live
python3 launch.py verify --live
```

预检检查域名格式、模式和必填项。start 会等待容器就绪，从主机通过域名检查 HTTPS /health。还需从外部网络检查访问与首字延迟。verify 默认只检查健康状态。要核对一次真实调用，在管理员后台给专用成员配置小额预算及余额后，运行 python3 launch.py verify --live --paid-probe。仅在确认域名属于自己后输入本站成员密钥，输入 YES 将发送一次最多输出 16 Token 的非流式请求并核对结算。超时先查原请求编号，勿直接重发。流式输出需另外在网页确认。

## 计费与风控

真实服务先填写 .env 的 MESSAGES_URL（完整 HTTPS 地址）、MODEL、MODEL_KEY、INPUT_PRICE 和 OUTPUT_PRICE（美元/百万 Token，正数，最多 3 位小数）、CNY_PER_USD 和 MARKUP。缓存读写默认使用输入价，有区别时必须配置 CACHE_READ_PRICE 和 CACHE_WRITE_PRICE。原生运行使用环境变量，不自动读取 .env。可选 ALERT_URL 接收自有 HTTPS Webhook。不要把上游密钥发给成员。建议先在上游设置小额硬上限并关闭自动续充。

- 价格计算示例仅用于理解。若每美元按 7.2 元、倍率 1.35，1 美元成本对应 9.72 元售价。真实模式必须明确配置。人民币以百万分之一元计算，手工调账精确到分。计费仅支持固定单价文本，未覆盖阶梯价、工具费等额外项目。
- 客户端 POST /v1/messages 需要 Bearer 或 x-api-key 和 Idempotency-Key。每个新请求生成一个 8–100 位编号，使用字母、数字、下划线、点、冒号或连字符。同一成员的重试沿用编号，已接收则返回 409，不重放响应。请求体 1 MiB，支持文本和部分工具调用字段，max_tokens 1–4096。GET /v1/usage 和 /v1/funds 查询本人数据。普通网页自动生成编号。
- 默认美元成本上限为每人每天 3、每月 36、团队每月 180，UTC 自然日和自然月。每人同时 2 个请求、每分钟 20 个、每小时 300 个，平台同时 10 个。每日次数可调。预扣按请求字节数加余量及最大输出估算，可能偏高。上游成本高于预扣时用户最多扣冻结金额，差额由运营方承担，不能据此保证上游绝不超支。
- 钱包仅做线下已收款和已退款的记账，没有接入支付或自动转账。交易单号全平台唯一。同笔操作不得换单号重试。流水有 SQLite 触发器阻止常规修改与删除，拥有数据库文件权限者仍可改库。毛利为当月已结算请求收入减按请求汇率估算的模型成本，不含税、固定成本或待核算项目。
- 中断、异常、缺少最终用量时保留冻结款。对照上游账单后在待核算填写实际美元成本，确认未计费才填 0。按原费率结算，只能核销一次。对账脚本读取指定 UTC 日期的完整外部 CSV，字段 request_id,cost_usd。运行 python reconcile.py 2026-12-18 provider.csv 输出差异，退出码 1 表示有差异；不自动改账。需自行从上游导出并统一列名。无请求号的项目需人工核对。
- 连续五次上游失败触发 60 秒暂停。配置告警后向指定地址发送服务名、事件及时间。单次告警无重发保证。上游连接超时 10 秒、读取等待 90 秒，拉取上游响应预算约 300 秒。不自动重发生成请求。
- 不把消息正文写进网关数据库。上游收到请求内容，仍应避免提交不适合外发的信息。避免记录请求头、请求体和凭据。原生使用安全 Cookie 时需 HTTPS。

## 备份和恢复

原生运行 python backup.py 立即生成快照，python backup.py loop 每小时一次。Compose 的 snapshots 自动运行，保留最近 168 份 Fernet 加密快照，快照不包含有效登录会话。备份在本机并不防主机损坏。请离线保存 private/backup.key 以及管理员配置，并限制读取权限。Compose 可在受保护的终端执行以下操作，勿提交导出的密钥。

```sh
umask 077
mkdir -m 700 -p private
docker compose cp gateway:/srv/private/backup.key private/backup.key
docker compose cp gateway:/srv/private/auth.json private/auth.json
```

可选异地复制脚本只适用于 Compose。先在宿主机准备受限 SSH 账号、专用密钥与已核验的 known_hosts。配置 BACKUP_HOST 为 SSH 配置别名，BACKUP_PATH 为目标绝对目录，每天定时运行 sh offsite.sh。脚本只发送加密快照，不传密钥。异地保存周期和失败告警由目标方配置。

恢复时先停服并保全当前数据。使用与快照匹配的 private/backup.key，在本机虚拟环境执行 python backup.py restore backups/文件名.enc fresh。目标目录必须不存在。脚本验证密文和 SQLite 后创建 fresh/gateway.db。原生可指定 DATA_DIR=fresh 启动隔离验证。Compose 需将验证后的库导入新的空卷，确保 UID 10001 可写。恢复到较早快照会回退交易和会话外的安全状态，须逐笔核对快照之后的入账、消费及退款，检查暂停名单、轮换可能恢复有效的旧密钥，再开放流量。备份不能恢复 .env 或丢失的备份密钥。

## 测试

运行 python -m unittest -v。使用临时数据库和模拟上游，无需生产密钥。正式开放前请在独立环境验证证书、反向代理、实际模型用量与账单、外部告警、快照异地恢复。
