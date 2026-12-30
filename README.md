# TsingWin 供应商管理系统 SRM v3

SRM 工作台提供供应商总览、三大准入板块、库存台账、资格附件和审计。FastAPI 与 Vue 前端分开运行，远程 AI 平台通过标准库 HTTP CLI 接入。

默认 AI 公司模板延续 v2 的功能与权限口径。行业 YAML 使用分组 `dicts` 和 `roles`，支持旧格式导入。通用企业模板切换用法见 [行业模板安装指南](docs/PRODUCT_TEMPLATES.md)。

业务依据：[产品需求](docs/srm_prd.md)、[架构设计](docs/srm_architecture.md)。

## 独立前端（阶段 3）

先按下方后端步骤启动 SRM，另开终端进入 `frontend/`：

```powershell
cd frontend
npm ci
npm run dev
```

访问 [供应商工作台](http://127.0.0.1:5174)。开发端口默认 `5174`，`/api` 代理至 `http://127.0.0.1:8001`；可通过 `frontend/.env` 覆盖 `frontend/.env.example` 中的配置。现有 CRM 端口和代码不受影响。

顶栏可切换七名员工。工作区包含供应商总览、准入推进中、合格供应商池、风险与停用池、库存台账和授权审计。阶段变更后自动流转。名录支持查重、考察时间轴、资格附件、供货维护、多选和权限内导出。

```powershell
npm run build
```

输出位于 `frontend/dist/`。生产静态部署需要为 `/api` 配置反向代理；`npm run preview` 仅预览构建文件，不等同于带 API 代理的开发服务。详见 [前端说明](frontend/README.md) 与 [阶段 3 验证摘要](docs/STAGE3_VALIDATION.md)。

## 独立 srm-skill（阶段 2）

ZIP 解压后得到 `srm-skill/` 文件夹，包含技能指令、参考文档、CLI 和配置模板。[Skill 指令](skill/SKILL.md) · [命令参考](skill/references/cli.md) · [HTTP CLI](skill/srm_query.py) · [配置模板](skill/config.example.json) · [技能 ZIP](dist/srm-skill.zip)

客户端只需 Python 3.11+。部署时将 `config.example.json` 复制为与 `srm_query.py` 同级的 `config.json`，填写服务地址与可选的已授权工号。随后可从任意目录用脚本完整路径运行。未设置身份时，以下命令以只读服务身份 `EMP008` 查询。

```powershell
python .\skill\srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
```

地址依次取 `--api-base`、`SRM_API_BASE`、`api_base_url`、`http://127.0.0.1:8001`。身份依次取 `--user-id`、`SRM_USER_ID`、`default_user_id`、`EMP008`。所有请求固定使用 `X-Client-Source: ai_skill`，查询结果按后端权限脱敏。CLI 输出的 `request_user_id` 用于标注实际使用的工号。部署配置 `skill/config.json` 已由 Git 忽略，ZIP 中只包含配置模板。

CLI 提供名录、库存、详情、预警、汇总与只读审计查询，以及建档、编辑主档、新增和编辑供货项、追加跟进、更新常规阶段。使用 `python .\skill\srm_query.py --help` 或对应子命令的 `--help` 查看参数。CLI 不提供删除、冻结停用或锁库，写入失败不会自动重试。

默认库存查询保留所有合作阶段，常规询货应显式加 `--only-qualified`；使用 `--all` 读取所有可见分页，避免把第一页当成全量。`--only-qualified` 只筛选准入阶段和供货状态，资质、跟进风险应通过预警核对。详情按编码或名称精确匹配并拒绝同名歧义，最多返回最近 5 条可见跟进。看板无权限时保留后端 403，不在客户端构造替代统计。

成功输出为 UTF-8 JSON，退出码为 `0`；请求或配置错误向 stderr 输出 JSON 并返回 `1`；参数错误返回 `2`。HTTP 错误、超时、断流、重定向和非法响应均受控处理；禁止跟随重定向转发员工身份。

重新打包及只读双角色验收：

```powershell
.\.venv\Scripts\python .\scripts\package_srm_skill.py
# 使用下节签发的总负责人令牌执行只读业务验收。
.\.venv\Scripts\python .\scripts\test_srm_skill_inventory.py --api-base http://127.0.0.1:8001 --manager-switch-token $grant.token
# 全部后端与 CLI 回归，写入测试仅使用临时数据库和临时端口。
.\.venv\Scripts\python -m pytest -q
```

验收脚本分别用 `EMP003` 郭总和 `EMP008` 只读服务身份调用真正的 CLI，确认前者可见底价、后者可见库存/交期且敏感字段缺失。可用 `--manager-user`、`--sales-user` 指定测试环境中的对应身份。打包脚本只包含明确列出的发布文件，输出可复现的 `dist/srm-skill.zip`；阶段 2 记录见 [验证摘要](docs/STAGE2_VALIDATION.md)。

### AI 短时令牌

默认严格模式只校验 `ai_skill` 通道。默认只读服务工号 EMP008 可直接查询，其他工号须出示为本人签发的 SRM 令牌。管理员在本机通过环境变量或后端本地配置设置 `DEMO_SWITCH_PIN`，并在启动后执行以下命令。PIN 留空会关闭签发和吊销。`DEMO_SWITCH_TTL_MINUTES` 默认 15，单次上限 60 分钟。开关和默认工号分别为 `AI_ROLE_SWITCH_STRICT`、`AI_DEFAULT_USER_ID`。

```powershell
$grant = .\.venv\Scripts\python .\scripts\issue_switch_token.py issue --target EMP003 --reason "验收供应商看板" --ttl 15 | ConvertFrom-Json
.\.venv\Scripts\python .\skill\srm_query.py --user-id EMP003 --switch-token $grant.token get-supplier-summary
.\.venv\Scripts\python .\scripts\issue_switch_token.py revoke --token-id $grant.token_id
```

签发与吊销走 `POST /api/demo/switch-tokens` 和 `POST /api/demo/switch-tokens/revoke`，由 `X-Demo-Switch-Pin` 鉴权。令牌明文仅在签发响应返回一次，认证凭据存为 SHA-256 哈希。审计关联编号，历史审计保留原值。演示 Web 身份机制仍限可信本地环境，远程调用应使用可信 HTTPS。

## 本地启动

需要 Python 3.11 或更新版本。在本项目根目录使用 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
if (-not (Test-Path -LiteralPath backend/.env)) {
    Copy-Item -LiteralPath backend/.env.example -Destination backend/.env
}
.\.venv\Scripts\python -m backend.seed_data
.\.venv\Scripts\python -m backend
```

默认访问 [OpenAPI 文档](http://127.0.0.1:8001/docs)，健康检查为 `/health`。启动端口从 `backend/.env` 的 `SRM_PORT` 读取，Python 启动代码中没有端口默认值；缺少端口配置时启动会明确报错。修改配置后重启进程。请从项目根目录运行上述模块命令，以保持 `backend` 包导入路径正确。

```dotenv
SRM_HOST=127.0.0.1
SRM_PORT=8001
SRM_DATABASE_URL=sqlite:///./data/srm.db
SRM_DEMO_AUTH_ENABLED=true
```

相对 SQLite 路径以 `backend/` 为基准。默认数据库为 `backend/data/srm.db`，操作系统环境变量可覆盖 `.env`。Git 忽略本地配置、SQLite 数据库和 `backend/data/uploads/`。启动时执行 v2 增量迁移，种子命令可用于初始化演示数据。

## 请求身份与演示账号

业务 API 必须携带 `X-User-Id` 和 `X-Client-Source`。用户头支持员工工号或本地整数 ID；来源只接受 `web` / `ai_skill`。未知或停用身份不能访问。

| 员工工号 | 姓名 | 角色值 | 部门 | 范围 |
| --- | --- | --- | --- | --- |
| EMP002 | 晟总 | `company_leader` | 总裁办 | 全公司业务和审计 |
| EMP003 | 郭总 | `company_leader` | 总裁办 | 全公司业务和审计 |
| EMP004 | 岑 | `ai_expert` | 市场部 | 共享询货、本人档案维护 |
| EMP005 | 庞 | `ai_expert` | 市场部 | 共享询货、本人档案维护 |
| EMP006 | 张 | `ai_expert` | 销售部 | 共享询货、本人档案维护 |
| EMP011 | 马 | `ai_expert` | 销售部 | 共享询货、本人档案维护 |
| EMP010 | 系统管理员 | `system_admin` | 总裁办 | 准入后明文查询、跟进、附件读取和审计 |
| EMP008 | AI 询货 | `salesperson` | 销售部 | Skill 默认只读服务身份 |

部门采用平级字典，权限按角色、供应商阶段和负责人校验。Web 账号菜单展示上表七名员工。

这些请求头用于本地演示身份选择，不能作为生产环境身份认证。默认只监听本机回环地址；演示期间请保持这一设置，避免将可自由选择身份的接口暴露到公共网络。设置 `SRM_DEMO_AUTH_ENABLED=false` 会关闭该身份入口，所有业务请求返回 401；生产部署需接入可信身份提供方。健康检查与 OpenAPI 文档不要求演示身份。

EMP001、EMP007、EMP009 已停用，旧库保留历史账号引用。跨系统调用需显式配置已确认的员工映射。

查询示例：

```powershell
$srmHeaders = @{ 'X-User-Id' = 'EMP008'; 'X-Client-Source' = 'web' }
Invoke-RestMethod 'http://127.0.0.1:8001/api/suppliers/inventory?sku=SKU-A100&only_qualified=true' -Headers $srmHeaders
```

## API 契约

列表、库存和审计分页结果使用 `items`、`total`、`page`、`page_size`。默认 `page=1`、`page_size=20`，页码范围为 1–1,000,000，每页范围为 1–100。接口详情及字段约束以 `/docs` 为准。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/users` | 当前身份有权限查看的启用员工（数组） |
| GET | `/api/suppliers` | 供应商分页、筛选及脱敏目录 |
| GET | `/api/suppliers/inventory` | 按 `sku` 精确查询或 `keyword` 搜索品名/SKU；支持 `only_qualified` |
| GET | `/api/suppliers/summary` | 权限范围内的看板指标及类别、阶段、等级分布 |
| GET | `/api/suppliers/alerts` | 逾期跟进、资质临期/过期及库存紧张预警 |
| GET | `/api/suppliers/duplicates` | 使用 `supplier_name` / `contact_info` 查重，支持 `exclude_id` |
| GET | `/api/suppliers/export` | UTF-8 BOM CSV 导出 |
| GET | `/api/suppliers/inventory/export` | 目录 CSV，包含交付时效字段 |
| GET | `/api/suppliers/{id}` | 主档、供货目录及考察时间轴 |
| POST | `/api/suppliers` | 新建供应商，缺省时生成唯一业务编码 |
| PATCH | `/api/suppliers/{id}` | 更新主档，字段 Diff 留痕 |
| POST | `/api/suppliers/{id}/stage` | 受控合作阶段变更 |
| POST | `/api/suppliers/{id}/assignment` | 负责人和协作人转派 |
| POST | `/api/suppliers/{id}/followups` | 追加考察/沟通记录并回写主档 |
| POST | `/api/suppliers/{id}/items` | 新增供货目录 |
| PATCH | `/api/suppliers/{id}/items/{item_id}` | 维护库存、MOQ、分类时效与底价 |
| GET/POST | `/api/suppliers/{id}/attachments` | 授权列表、上传附件 |
| GET | `/api/suppliers/{id}/attachments/{attachment_id}/download` | 通过权限校验后下载 |
| GET | `/api/audit-logs` | 按权限查看审计 Diff |

供应商列表、库存、看板及对应 CSV 导出支持 `pool=admission|qualified|risk`。准入推进中覆盖资质初审、打样评测、商务议价，合格供应商池覆盖合格准入，风险与停用池覆盖观察整改、冻结停用。列表和台账按 `COALESCE(last_followup_at, created_at) DESC` 排列。

`supplier_type`、`sub_category`、`stage`、`qualification_status`、`item_status`、`owner_id`、`grade` 可重复传参或用半角逗号分隔。同字段取并集，跨字段取交集。例如 `?qualification_status=expiring,expired` 与 `?qualification_status=expiring&qualification_status=expired` 等价。资质选项依次是有效 `valid`、即将到期 `expiring`、已过期 `expired`、待完善 `missing`。当天至未来 30 天含两端为即将到期。名录保留 `keyword`、`need_support`、`overdue`、`low_stock`，冻结停用供应商不计逾期跟进。库存的物料状态筛选直接作用于目录记录。

库存查询的 `only_qualified` 默认为 `false`，显式传 `true` 时仅返回「合格准入」供应商，且排除「暂停供货」目录项。非服务外包的目录交期为空时回退到供应商默认交期。服务外包使用最多 200 字符的可空完成时间指标，自定义二级分类最多 100 字符。两种时效字段仍保留在数据库。API 返回不适用的字段为 `null`，CLI 仅展示适用字段。

预警接口返回 `overdue`、`qualification_expiring`、`qualification_expired` 和 `tight_inventory` 四组列表。`expire_days` 默认 30，可设为 0–365。看板允许总负责人和系统管理员按各自可见范围访问，返回 `total`、`qualified_count`、`a_grade_ratio`、`estimated_annual_amount`、资质/库存预警计数及 `by_type`、`by_stage`、`by_grade` 分组。

新建供应商必填 `supplier_name`、`supplier_type`、`contact_name`、`contact_info`、`source_channel`。默认等级为「待评估」、阶段为「资质初审」、负责人为操作者。`need_support=true` 时须填写 `support_detail`。只有总负责人可在 Web 端分派。类别新增「硬件设备」，服务外包二级分类新增「知识产权」。

## 权限与脱敏

- 晟总和郭总同权，管理全公司三大板块、台账、附件与审计。分派和冻结仅限 Web。
- 四位 AI 专家共享全公司的基础名录和库存，底价、账期、年采额、联系信息、内部备注和资格附件按负责人隔离。本人负责的记录可维护主档、目录、附件及跟进。Web 协作人可追加跟进，商业字段和附件仍按归属隔离。
- 系统管理员可查合格准入、观察整改、冻结停用范围内的完整业务字段、目录和附件，可查看及下载附件、追加跟进、只读查询公司审计。改阶段、分派、冻结以及主档和目录写入均返回 403。
- EMP008 可查询脱敏名录和库存。底价、商业字段及附件受限。所有角色均无物理删除或篡改历史的 API。

AI 通道禁止冻结停用，包含通过新建、主档编辑或跟进的间接变更。AI 审计仅允许 EMP002、EMP003、EMP010 凭匹配的有效 SRM 短时令牌查询，CLI 输出变更字段名用于摘要。

查重命中无权公开的记录时只返回 `restricted_match`，隐藏身份与数量。CSV 导出限总负责人，沿用查询范围、UTF-8 BOM 和公式注入防护。

每次业务变更与审计在同一事务提交。审计保存操作人、`web`/`ai_skill` 来源、操作目标及 `changes_json` 字段前后值；库存维护及跟进回写同样留痕。

## 数据与测试

空库初始化包含七名员工、一个只读 Skill 服务账号、150 家供应商、450 条目录和 600 条跟进，各合作阶段 25 家。

升级旧库前备份 SQLite。启动时自动将旧「初次寻源」并入「资质初审」，更新已知员工与部门映射，并在提交前检查外键。已有供应商、附件、目录、令牌和审计历史继续使用原有引用。种子命令可重复执行，保留已有业务编辑，并回填服务外包的空白二级分类。

```powershell
.\.venv\Scripts\python -m backend.seed_data --database backend/data/srm.db
```

```powershell
.\.venv\Scripts\python -m pytest -q
```

测试覆盖角色边界、本人敏感数据隔离、查询脱敏、查重防泄密、资质预警、库存交期回退、CSV 公式防护、审计 Diff、AI 冻结拦截及种子幂等性。测试使用独立临时数据库，不改动演示数据库。

阶段 1 验证为 **158 passed，0 failed**；阶段 2 新增 45 项 CLI/打包测试后，全量验证为 **203 passed，0 failed**。完整记录见 [阶段 1 验证摘要](docs/STAGE1_VALIDATION.md) 和 [阶段 2 验证摘要](docs/STAGE2_VALIDATION.md)。已保存后端验证环境的依赖快照 `backend/requirements.lock.txt`，需要复现相同版本时可用其替换安装命令中的 `requirements.txt`；客户端 CLI 本身不需要这些依赖。

```text
backend/
  api/          HTTP 路由与请求依赖
  core/         配置、数据库、统一权限与脱敏策略
  models/       SQLAlchemy 业务表及枚举
  schemas/      Pydantic 写入契约与输入校验
  services/     查询、业务变更、序列化和审计
  tests/        pytest 回归用例
  seed_data.py  幂等演示数据初始化
```
