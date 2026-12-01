# 会员空间平台 · 供需互补度打分因子与需求能力配对表

工单【S3-MATCH-017】的交付物：`match_pairing` 配对表（模型 + 迁移 + 种子）、随 `algo_version`
版本化的修订服务、互补度因子函数、权限门禁、HTTP 接口，以及 105 条真实数据库用例。

- 技术栈：Python 3.11 / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16
- 业务表统一七列：`id`(UUID)、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`
- 配置与密钥只从环境变量读取；仓库内没有任何连接串、口令或固定地址
- 全部数据均为虚构样例：8 个需求类型、8 个能力编码、11 条配对、10 组供需对

## 1. 目录结构（全量文件树）

```
app/__init__.py
app/main.py                              ASGI 应用工厂、401/403 异常处理、/healthz
app/core/__init__.py
app/core/db.py                           Base / engine / session 工厂；DSN 只读 MATCH_DATABASE_URL；约束命名约定
app/core/fields.py                       统一七列混入（UUID 主键、org/site、审计时间、软删除）
app/core/auth.py                         权限码、角色到权限映射、Principal、require_permission（401/403）
app/core/identity.py                     签名身份：HMAC-SHA256 校验 X-Principal、时间窗、角色白名单、明文头 403
app/match/__init__.py
app/match/models.py                      match_pairing 模型：唯一约束、强度与版本 CHECK、两个查询索引
app/match/seed.py                        版本 1 的 11 条种子；幂等；打印整表
app/match/pairings.py                    当前版本推导、按版本读取、复制式发布修订、版本回退
app/match/factor.py                      互补度因子：跳过未确认 AI 标签、取最大强度、0-1 分、证据
app/match/stubs.py                       S2-TAX 标签中心与供给条目的接口桩（见第 9 节对接点）
app/match/api.py                         四个接口的路由（见第 6 节）
alembic.ini                              迁移入口配置
pyproject.toml                           pytest 配置（Warnings 策略、测试路径）
requirements.txt                         运行依赖：fastapi / sqlalchemy / alembic / psycopg
requirements-dev.txt                     测试依赖：pytest / httpx
migrations/env.py                        读 MATCH_DATABASE_URL 的 Alembic 环境
migrations/script.py.mako                迁移脚本模板
migrations/versions/0001_match_pairing.py  建 match_pairing 表、唯一约束、两条 CHECK、两个索引
tools/__init__.py
tools/bootstrap_database.py              按 MATCH_ADMIN_DATABASE_URL 建库，已存在则跳过
tools/run_factor_cases.py                10 组虚构供需对逐行 expected/actual
tools/check_algo_version.py              发布修订：版本递增、旧版本不变、回退
tools/demo_api.py                        接口演示：GET 配对全集、无签名 401、明文头 403、POST 打分与证据
tests/__init__.py
tests/support.py                         虚构租户/操作人/确认时间与 10 组参数表（与工具共用）
tests/conftest.py                        建独立 schema（PG 跑真实迁移、SQLite 跑 metadata）、提供 session/api_client 夹具、每用例前清表、注入测试签名密钥
tests/test_models.py                     12 条：七列、唯一约束、CHECK、精度、软删除
tests/test_seed.py                       16 条：11 条种子、主次层级、幂等、拒绝回填旧版本
tests/test_versioning.py                 17 条：版本推导、发布、历史只读、回退、异常分支
tests/test_permissions.py                8 条：401/403、角色权限、服务层越权
tests/test_factor.py                     25 条：10 组参数化、未确认 AI 对照、证据键、取最大
tests/test_api.py                        12 条：四端点状态码与响应体、404、409
tests/test_identity.py                   15 条：缺签名、错签名、篡改角色、过期、未知角色、明文头 403、密钥或容差缺失/越界拒启动
docs/checks/alembic-upgrade.log          迁移执行日志（230 字节）
docs/checks/seed-pairings.log            11 条配对整表（916 字节）
docs/checks/factor-cases.log             10 组逐行结果 + AC2 对照（1558 字节）
docs/checks/algo-version.log             版本递增与旧版本不变（483 字节）
docs/checks/api-pairings.log             GET 全集 / 无签名 401 / 明文头 403 / 打分实测（1111 字节）
docs/checks/pytest.log                   105 条逐条结果，末行 105 passed（1495 字节）
docs/checks/pytest-junit.xml             机器可读，105 testcase / 0 失败（11940 字节）
```

用例数（参数化后合计 105）：`test_models` 12、`test_seed` 16、`test_versioning` 17、
`test_permissions` 8、`test_factor` 25、`test_api` 12、`test_identity` 15。

## 2. 依赖与安装

运行依赖：Python 3.11+、PostgreSQL 16（本单不需要 pgvector，表里没有向量列）。

```powershell
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt   # 测试需要 pytest 与 httpx
```

预期输出：`Successfully installed ...` 若干行，退出码 0。

## 3. 配置（全部来自环境变量）

| 变量 | 用途 |
| --- | --- |
| `MATCH_DATABASE_URL` | 应用与迁移使用的 DSN（SQLAlchemy 形式，驱动 `postgresql+psycopg`） |
| `MATCH_TEST_DATABASE_URL` | 测试用 DSN；不设置时测试退化为内存 SQLite 轨道 |
| `MATCH_ADMIN_DATABASE_URL` | 仅建库脚本使用，指向同实例的维护库 |
| `MATCH_SEED_ORG_ID` / `MATCH_SEED_SITE_ID` | 种子与证据脚本使用的虚构租户 |
| `MATCH_SEED_ACTOR` | 写操作的操作人标识，默认 `ops-supervisor-01` |
| `MATCH_ORG_ID` / `MATCH_SITE_ID` | 证据脚本使用的租户，默认同上 |
| `IDENTITY_SIGNING_KEY` | 请求身份签名密钥（至少 16 字符）；**必填、无默认值**，缺失时进程拒绝启动 |
| `IDENTITY_CLOCK_TOLERANCE_SECONDS` | 签名时间窗（秒）；**必填、无默认值**，取值 1–300，缺失或越界即拒绝启动 |

DSN 本身不进仓库、不进日志：证据日志里的连接信息已被脚本排除。

## 4. 信任边界（请求身份签名）

服务不信任任何明文身份头。网关用共享密钥对 `<agent_id>|role|ts` 做 HMAC-SHA256，把
`X-Principal: <agent_id>.<role>.<ts>.<hex>` 转发给服务；服务逐个校验时间窗、角色白名单与签名，
任一不满足即 401。旧的明文头（`X-Actor-Id`、`X-Actor-Roles`、`X-Actor-Permissions`、`X-Role`）
一律 403：网关配错或服务被直连时失败关闭，而不是降级成可伪造的身份。

- 签名密钥：环境变量 `IDENTITY_SIGNING_KEY`（至少 16 字符），只从进程环境读取；未配置时
  `create_app()` 直接抛 `ConfigError`，进程不启动，因此不存在“没密钥就放行”的窗口。
- 时间窗：`IDENTITY_CLOCK_TOLERANCE_SECONDS` 必填、无默认值，取值 1–300 秒（上限即网关与服务的时钟漂移假设），越界或缺失都在启动时抛 `ConfigError`；请求时间戳超出该窗口即 401 `stale_identity`。两项配置都不接受任何默认值。
- 角色白名单：`ops_supervisor` / `member`，其它值 401 `unknown_role`；`match.pairing.config`
  只按签名校验后的 role 判定，请求头里另写的角色不参与授权。
- 密钥轮换：先把新密钥写进服务环境变量并重启（旧密钥签名在窗口内仍验收），再切换网关的签名
  密钥；`ts` 窗口（默认 300 秒）过后旧密钥自然失效，无需改代码、无需用户重新登录。
- 信任方向是单向的：服务只认签名，不认来源 IP，也不读明文头。

## 5. 建库、迁移与种子
```powershell
# 1) 建库（已存在则跳过；不会删除任何库）
python -m tools.bootstrap_database
# 2) 建表
python -m alembic upgrade head
# 3) 写入版本 1 的 11 条配对（重复执行不会重复写入）
python -m app.match.seed
```

预期输出（节选，完整见 `docs/checks/alembic-upgrade.log` 与 `seed-pairings.log`）：

```
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_match_pairing, create match_pairing
seed: algo_version=1 inserted=11 existing=0
1  demand_customer  cap_channel_resource        1.000  primary    ops-supervisor-01
1  demand_customer  cap_brand_communication     0.500  secondary  ops-supervisor-01
rows_total=11
```

## 6. 运行接口

```powershell
python -m uvicorn app.main:app --port 8000
```

预期输出末行：`Application startup complete.`（端口任选，命令只写参数，不写地址）。启动只用 `MATCH_DATABASE_URL` 一个变量；`MATCH_ADMIN_DATABASE_URL` 仅建库脚本、`MATCH_TEST_DATABASE_URL` 仅测试轨道使用。

调用方带三个请求头：签名身份 `X-Principal`（见第 4 节）、`X-Org-Id`、`X-Site-Id`。
明文身份头会被 403 拒绝，不要再使用。

```powershell
$env:MATCH_BASE_URL = "替换为本次部署的访问地址"
python -c "from app.core.identity import sign_principal; print(sign_principal('member-01', 'member'))"
curl.exe -s "$env:MATCH_BASE_URL/api/match/pairings" `
  -H "X-Principal: <上一步输出的值>" -H "X-Org-Id: <租户 UUID>" -H "X-Site-Id: <站点 UUID>"
```

返回体：`algo_version`、`is_current`、`available_versions`、`count`、`items[]`；
带 `?algo_version=1` 可读历史版本，读不到返回 404。

## 7. 配对表说明（版本 1 种子）

| 需求类型（demand_type_code） | 中文 | 能力（capability_code） | 中文 | 强度 | 层级 |
| --- | --- | --- | --- | --- | --- |
| demand_customer | 找客户 | cap_channel_resource | 渠道资源 | 1.0 | 主配对 |
| demand_customer | 找客户 | cap_brand_communication | 品牌传播 | 0.5 | 次配对 |
| demand_channel | 找渠道 | cap_channel_resource | 渠道资源 | 1.0 | 主配对 |
| demand_funding | 找资金 | cap_funding | 资金 | 1.0 | 主配对 |
| demand_tech | 找技术 | cap_product_tech | 产品技术 | 1.0 | 主配对 |
| demand_talent | 找人才 | cap_talent | 人才 | 1.0 | 主配对 |
| demand_venue | 找场地 | cap_venue_space | 空间场地 | 1.0 | 主配对 |
| demand_policy | 政策申报 | cap_government_relation | 政府关系 | 1.0 | 主配对 |
| demand_policy | 政策申报 | cap_professional_service | 专业服务 | 0.5 | 次配对 |
| demand_overseas | 出海 | cap_channel_resource | 渠道资源 | 0.5 | 次配对 |
| demand_overseas | 出海 | cap_professional_service | 专业服务 | 0.5 | 次配对 |

需求原文只对「找客户」「政策申报」写了主次两档；「找渠道／找资金／找技术／找人才／找场地」
只写了唯一配对，按主配对 1.0 处理；「出海」原文明确两个 0.5。

约束与索引：

- `UNIQUE (org_id, site_id, algo_version, demand_type_code, capability_code)`：同版本内一对编码只能出现一次
- `CHECK (strength > 0 AND strength <= 1)`、`CHECK (algo_version >= 1)`
- `ix_match_pairing_demand`、`ix_match_pairing_capability`：按需求类型／能力反查都是索引覆盖

## 8. 版本化与因子算法

**版本化（复制式）**：当前版本 = 该租户未删除行里最大的 `algo_version`（空表为 0，不另设版本表，
不存在版本表与行数据不同步的问题）。发布修订时把当前版本整表复制到 `algo_version + 1`，
再在副本上应用增／改／删（`strength=None` 表示新版本里去掉该配对），历史版本的行一个字节都不动。
因此 AC4 的「修改后 algo_version 递增」与「旧版本可读、行数不变」是同一套复制逻辑的自然结果。

**回退**：`DELETE /api/match/pairings/versions/{n}` 只允许对当前版本，把它整版软删除（`deleted_at`），
上一版自动重新成为当前版本；软删除的行仍在表里可审计。这是应急回退路径，不参与日常修订。

**因子**：

1. 取候选能力（供给条目的 `capability`，或企业标签里已确认的能力），跳过 `source=ai` 且 `confirmed_at` 为空的标签；
2. 在指定版本（默认当前版本）里查 `(需求类型, 能力)` 的强度，取其中最大值；
3. 输出 0-1 分（主配对 1.0、次配对 0.5、无配对 0.0），并把每个命中写成证据：
   命中的配对编码、来源字段路径（`company.tags.capability` 或 `supply_item.capability`）、
   标签确认时间（ISO 8601）、来源记录 id、所用版本。

## 9. 对接点（后续工单替换处）

| 依赖 | 本单做法 | 替换点 |
| --- | --- | --- |
| S2-TAX 字典与标签中心 | `app/match/stubs.py` 的 `CompanyStub`/`CompanyTagStub` | `tags_from_company()`：接真实标签查询，保证 `source`、`confirmed_at` 两个字段语义不变 |
| 资源对接／供给条目 | `SupplyItemStub` | `tags_from_supply_item()`：接真实供给条目，把发布时间作为确认时间 |
| 统一鉴权 | `X-Principal` 签名校验（`app/core/identity.py` 与 `app/match/api.py: get_principal`） | 换成网关的登录态签名，`Principal` 字段保持不变 |
| 匹配引擎 | 本单只提供因子与证据 | `score_candidates()` 可直接作为排序信号被匹配引擎调用 |

## 10. 测试

```powershell
# PostgreSQL 16 轨道（真实库，先建库并迁移，测试自己会清表）
$env:MATCH_TEST_DATABASE_URL = "<本机 PostgreSQL 16 的 DSN>"
python -m pytest -o addopts= -q

# 不设 DSN 时走内存 SQLite 轨道（同一套用例，仅 DDL 来源不同）
Remove-Item Env:MATCH_TEST_DATABASE_URL
python -m pytest -o addopts= -q
```

预期输出：`105 passed`（PostgreSQL 轨道）；SQLite 轨道 `104 passed, 1 skipped`，跳过的 1 条是
只对 PostgreSQL 有意义的 `numeric(4,3)` 精度断言。完整日志见 `docs/checks/pytest.log`，
机器可读结果见 `docs/checks/pytest-junit.xml`。

## 11. 证据脚本

```powershell
python -m tools.run_factor_cases   # 10 组虚构供需对，逐行 expected/actual，末行 summary
python -m tools.check_algo_version # 发布修订：版本 +1、旧版本行与 id 不变、新版本行数、回退
python -m tools.demo_api           # GET /api/match/pairings 与 POST /api/match/factor/score
```

对应日志：`docs/checks/factor-cases.log`、`docs/checks/algo-version.log`、`docs/checks/api-pairings.log`。

## 12. 已知边界

- 配对编码的取值域由 S2-TAX 字典决定，本单只校验编码格式（`^[a-z][a-z0-9_]{1,63}$`），字典到位后应补外键校验；
- 强度目前是人工给定的 1.0/0.5，模型只限制在 (0,1] 区间，允许后续出现 0.75 这类中间档；
- 因子只对单个需求类型逐条打分，需求条目本身的抽取、候选召回属于其他工单；
- 权益／套餐级别的配额限制不在本单范围。

## 13. 许可与数据

仅用于本工单交付评审；全部企业、标签、供给条目均为虚构样例，不含任何真实企业与个人信息。
