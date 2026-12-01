# 会员空间平台 · 供需互补度打分因子与需求能力配对表

工单【S3-MATCH-017】的交付物：`match_pairing` 配对表（模型 + 迁移 + 种子）、随 `algo_version`
版本化的修订服务、互补度因子函数、权限门禁、HTTP 接口，以及 90 条真实数据库用例。

- 技术栈：Python 3.11 / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16
- 业务表统一七列：`id`(UUID)、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`
- 配置与密钥只从环境变量读取；仓库内没有任何连接串、口令或固定地址
- 全部数据均为虚构样例：8 个需求类型、8 个能力编码、11 条配对、10 组供需对

## 1. 目录结构

```
app/core/fields.py    七列统一字段混入（UUID 主键、租户、审计时间、软删除）
app/core/db.py        Base / engine / session 工厂，DSN 只从 MATCH_DATABASE_URL 读
app/core/auth.py      权限门禁：角色隐含权限 + 显式授权
app/match/models.py   match_pairing 模型：唯一约束、强度与版本检查约束、两个查询索引
app/match/seed.py     版本 1 的 11 条种子（可重复执行、可打印整表）
app/match/pairings.py 当前版本推导、按版本读取、复制式发布修订、版本回退
app/match/factor.py   互补度因子：最大强度、0-1 归一分、证据（配对编码/字段路径/确认时间）
app/match/stubs.py    S2-TAX 标签中心与供给条目的接口桩（见第 8 节对接点）
app/match/api.py      GET/POST /api/match/pairings、DELETE 版本、POST /api/match/factor/score
app/main.py           ASGI 应用与 401/403 处理
migrations/           Alembic：0001_match_pairing
tests/                90 条用例（模型/种子/版本化/权限/因子/接口）
tools/                建库、种子与证据脚本（因子 10 组、版本变化、接口演示）
docs/checks/          真实运行日志与 junit 结果
```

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

DSN 本身不进仓库、不进日志：证据日志里的连接信息已被脚本排除。

## 4. 建库、迁移与种子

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

## 5. 运行接口

```powershell
python -m uvicorn app.main:app --port 8000
```

预期输出末行：`Application startup complete.`（端口任选，命令只写参数，不写地址）。

调用方需带四个请求头：`x-actor-id`、`x-org-id`、`x-site-id`、`x-actor-roles`
（角色 `ops_supervisor` 或 `member`）；也可用 `x-actor-permissions` 直接授权。

```powershell
$env:MATCH_BASE_URL = "替换为本次部署的访问地址"
curl.exe -s "$env:MATCH_BASE_URL/api/match/pairings" `
  -H "x-actor-id: member-01" -H "x-org-id: <租户 UUID>" -H "x-site-id: <站点 UUID>" `
  -H "x-actor-roles: member"
```

返回体：`algo_version`、`is_current`、`available_versions`、`count`、`items[]`；
带 `?algo_version=1` 可读历史版本，读不到返回 404。

## 6. 配对表说明（版本 1 种子）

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

## 7. 版本化与因子算法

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

## 8. 对接点（后续工单替换处）

| 依赖 | 本单做法 | 替换点 |
| --- | --- | --- |
| S2-TAX 字典与标签中心 | `app/match/stubs.py` 的 `CompanyStub`/`CompanyTagStub` | `tags_from_company()`：接真实标签查询，保证 `source`、`confirmed_at` 两个字段语义不变 |
| 资源对接／供给条目 | `SupplyItemStub` | `tags_from_supply_item()`：接真实供给条目，把发布时间作为确认时间 |
| 统一鉴权 | 请求头解析（`app/match/api.py: get_principal`） | 换成网关下发的登录态，`Principal` 字段保持不变 |
| 匹配引擎 | 本单只提供因子与证据 | `score_candidates()` 可直接作为排序信号被匹配引擎调用 |

## 9. 测试

```powershell
# PostgreSQL 16 轨道（真实库，先建库并迁移，测试自己会清表）
$env:MATCH_TEST_DATABASE_URL = "<本机 PostgreSQL 16 的 DSN>"
python -m pytest -o addopts= -q

# 不设 DSN 时走内存 SQLite 轨道（同一套用例，仅 DDL 来源不同）
Remove-Item Env:MATCH_TEST_DATABASE_URL
python -m pytest -o addopts= -q
```

预期输出：`90 passed`（PostgreSQL 轨道）；SQLite 轨道 `89 passed, 1 skipped`，跳过的 1 条是
只对 PostgreSQL 有意义的 `numeric(4,3)` 精度断言。完整日志见 `docs/checks/pytest.log`，
机器可读结果见 `docs/checks/pytest-junit.xml`。

## 10. 证据脚本

```powershell
python -m tools.run_factor_cases   # 10 组虚构供需对，逐行 expected/actual，末行 summary
python -m tools.check_algo_version # 发布修订：版本 +1、旧版本行与 id 不变、新版本行数、回退
python -m tools.demo_api           # GET /api/match/pairings 与 POST /api/match/factor/score
```

对应日志：`docs/checks/factor-cases.log`、`docs/checks/algo-version.log`、`docs/checks/api-pairings.log`。

## 11. 已知边界

- 配对编码的取值域由 S2-TAX 字典决定，本单只校验编码格式（`^[a-z][a-z0-9_]{1,63}$`），字典到位后应补外键校验；
- 强度目前是人工给定的 1.0/0.5，模型只限制在 (0,1] 区间，允许后续出现 0.75 这类中间档；
- 因子只对单个需求类型逐条打分，需求条目本身的抽取、候选召回属于其他工单；
- 权益／套餐级别的配额限制不在本单范围。

## 12. 许可与数据

仅用于本工单交付评审；全部企业、标签、供给条目均为虚构样例，不含任何真实企业与个人信息。
