# 独立供应商管理系统 SRM

阶段 1 已实现独立 FastAPI 后端、SQLite 数据模型、演示数据、RBAC、脱敏和审计；阶段 2 已新增可跨机器使用的 HTTP CLI 与 `srm-skill`；阶段 3 已完成 Vue 3 + Vite + ECharts 前端。项目与 CRM 分开运行，不导入 CRM 代码、不访问 CRM 数据库，也不自动推送 Git。

业务依据：[产品需求](docs/srm_prd.md)、[架构设计](docs/srm_architecture.md)。

## 独立前端（阶段 3）

先按下方后端步骤启动 SRM，另开终端进入 `frontend/`：

```powershell
cd frontend
npm ci
npm run dev
```

访问 [供应商工作台](http://127.0.0.1:5174)。开发端口默认 `5174`，`/api` 代理至 `http://127.0.0.1:8001`；可通过 `frontend/.env` 覆盖 `frontend/.env.example` 中的配置。现有 CRM 端口和代码不受影响。

已提供供应商总览、权限内 KPI、准入漏斗和类别/等级分布、类别与快捷筛选、分页、合规导出、查重表单、考察时间轴、供货库存维护、负责人转派和审计 Diff。右上角可切换十个演示身份；页面权限与后端一致。无看板权限的身份只展示可见名录和预警指标，不请求受限汇总，隐藏年采额。

```powershell
npm run build
```

输出位于 `frontend/dist/`。生产静态部署需要为 `/api` 配置反向代理；`npm run preview` 仅预览构建文件，不等同于带 API 代理的开发服务。详见 [前端说明](frontend/README.md) 与 [阶段 3 验证摘要](docs/STAGE3_VALIDATION.md)。

## 独立 srm-skill（阶段 2）

ZIP 解压后得到 `srm-skill/` 文件夹，包含技能指令、参考文档、CLI 和配置模板。[Skill 指令](skill/SKILL.md) · [命令参考](skill/references/cli.md) · [HTTP CLI](skill/srm_query.py) · [配置模板](skill/config.example.json) · [技能 ZIP](dist/srm-skill.zip)

客户端只需 Python 3.11+。部署时将 `config.example.json` 复制为与 `srm_query.py` 同级的 `config.json`，填写服务地址与可选的已授权工号。随后可从任意目录用脚本完整路径运行。未设置身份时，以下命令以演示业务员 `EMP008` 查询。

```powershell
python .\skill\srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
```

地址依次取 `--api-base`、`SRM_API_BASE`、`api_base_url`、`http://127.0.0.1:8001`。身份依次取 `--user-id`、`SRM_USER_ID`、`default_user_id`、`EMP008`。所有请求固定使用 `X-Client-Source: ai_skill`，查询结果按后端权限脱敏。CLI 输出的 `request_user_id` 用于标注实际使用的工号。部署配置 `skill/config.json` 已由 Git 忽略，ZIP 中只包含配置模板。

七个子命令为 `search-suppliers`、`check-inventory`、`get-supplier-detail`、`get-supplier-alerts`、`get-supplier-summary`、`add-supplier-followup`、`update-supplier-stage`。使用 `python .\skill\srm_query.py --help` 或对应子命令的 `--help` 查看参数。CLI 不提供删除、冻结停用或任意端点调用，写入不会自动重试。

默认库存查询保留所有合作阶段，常规询货应显式加 `--only-qualified`；使用 `--all` 读取所有可见分页，避免把第一页当成全量。`--only-qualified` 只筛选准入阶段和供货状态，资质、跟进风险应通过预警核对。详情按编码或名称精确匹配并拒绝同名歧义，最多返回最近 5 条可见跟进。看板无权限时保留后端 403，不在客户端构造替代统计。

成功输出为 UTF-8 JSON，退出码为 `0`；请求或配置错误向 stderr 输出 JSON 并返回 `1`；参数错误返回 `2`。HTTP 错误、超时、断流、重定向和非法响应均受控处理；禁止跟随重定向转发员工身份。

重新打包及只读双角色验收：

```powershell
.\.venv\Scripts\python .\scripts\package_srm_skill.py
# 需已有可访问的、已初始化的 SRM 服务；只查询，不写业务数据。
.\.venv\Scripts\python .\scripts\test_srm_skill_inventory.py --api-base http://127.0.0.1:8001
# 全部后端与 CLI 回归，写入测试仅使用临时数据库和临时端口。
.\.venv\Scripts\python -m pytest -q
```

验收脚本分别用 `EMP003` 采购总监和 `EMP008` 业务员调用真正的 CLI，确认前者可见底价、后者可见库存/交期且敏感字段缺失。可用 `--manager-user`、`--sales-user` 指定测试环境中的对应身份。打包脚本只包含明确列出的发布文件，输出可复现的 `dist/srm-skill.zip`；阶段 2 记录见 [验证摘要](docs/STAGE2_VALIDATION.md)。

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

相对 SQLite 路径以 `backend/` 为基准。默认数据库为 `backend/data/srm.db`，操作系统环境变量可覆盖 `.env`。`.env`、数据库、虚拟环境和缓存均由 Git 忽略。启动时建表，演示数据由种子命令写入。重复执行种子命令只补缺失记录，保留已有业务修改。

## 请求身份与演示账号

业务 API 必须携带 `X-User-Id` 和 `X-Client-Source`。用户头支持员工工号或本地整数 ID；来源只接受 `web` / `ai_skill`。未知或停用身份不能访问。

| 员工工号 | 本地 ID | 职务 | 角色值 | 范围 |
| --- | ---: | --- | --- | --- |
| EMP001 | 1 | 董事长 | `decision_maker` | 全公司 |
| EMP002 | 2 | 总经理 | `company_leader` | 全公司 |
| EMP003 | 3 | 采购总监 | `department_manager` | `procurement` 部门 |
| EMP004 | 4 | 采购专员 | `buyer` | 本人；网页端另含协作 |
| EMP005 | 5 | 采购专员 | `buyer` | `procurement_other` 部门本人记录 |
| EMP006 | 6 | 质检支持 | `presales_support` | 需支持且指派本人 |
| EMP007 | 7 | 法务支持 | `presales_support` | 需支持且指派本人 |
| EMP008 | 8 | 一线业务员 | `salesperson` | 脱敏名录与参考库存 |
| EMP009 | 9 | 市场专员 | `marketing` | 脱敏名录与参考库存 |
| EMP010 | 10 | 系统管理员 | `system_admin` | 审计日志；无业务访问 |

这些请求头用于本地演示身份选择，不能作为生产环境身份认证。默认只监听本机回环地址；演示期间请保持这一设置，避免将可自由选择身份的接口暴露到公共网络。设置 `SRM_DEMO_AUTH_ENABLED=false` 会关闭该身份入口，所有业务请求返回 401；生产部署需接入可信身份提供方。健康检查与 OpenAPI 文档不要求演示身份。

角色值沿用 CRM 规范，并新增采购专员 `buyer`。当前 CRM 基线使用 `chairman`、`ceo` 等演示身份标识，并未保存 EMP 工号；SRM 按本期要求独立建立 EMP001–EMP010。后续双 Skill 接入时需显式配置身份映射，本阶段不修改 CRM 的账号或数据。

查询示例：

```powershell
$srmHeaders = @{ 'X-User-Id' = 'EMP008'; 'X-Client-Source' = 'web' }
Invoke-RestMethod 'http://127.0.0.1:8001/api/suppliers/inventory?sku=SKU-A100&only_qualified=true' -Headers $srmHeaders
```

## API 契约

列表、库存和审计分页结果使用 `items`、`total`、`page`、`page_size`。默认 `page=1`、`page_size=20`，页码范围为 1–1,000,000，每页范围为 1–100。接口详情及字段约束以 `/docs` 为准。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/users` | 已启用的演示员工名录（数组，需有效身份） |
| GET | `/api/suppliers` | 供应商分页、筛选及脱敏目录 |
| GET | `/api/suppliers/inventory` | 按 `sku` 精确查询或 `keyword` 搜索品名/SKU；支持 `only_qualified` |
| GET | `/api/suppliers/summary` | 权限范围内的看板指标及类别、阶段、等级分布 |
| GET | `/api/suppliers/alerts` | 逾期跟进、资质临期/过期及库存紧张预警 |
| GET | `/api/suppliers/duplicates` | 使用 `supplier_name` / `contact_info` 查重，支持 `exclude_id` |
| GET | `/api/suppliers/export` | UTF-8 BOM CSV 导出 |
| GET | `/api/suppliers/{id}` | 主档、供货目录及考察时间轴 |
| POST | `/api/suppliers` | 新建供应商，缺省时生成唯一业务编码 |
| PATCH | `/api/suppliers/{id}` | 更新主档，字段 Diff 留痕 |
| POST | `/api/suppliers/{id}/stage` | 受控合作阶段变更 |
| POST | `/api/suppliers/{id}/assignment` | 负责人和协作人转派 |
| POST | `/api/suppliers/{id}/followups` | 追加考察/沟通记录并回写主档 |
| POST | `/api/suppliers/{id}/items` | 新增供货目录 |
| PATCH | `/api/suppliers/{id}/items/{item_id}` | 维护库存、MOQ、交期与底价 |
| GET | `/api/audit-logs` | 按权限查看审计 Diff |

供应商列表支持 `keyword`、`supplier_type`、`stage`、`grade`、`owner_id`、`need_support`、`overdue` 和 `qualification_status` 筛选。资质状态为 `expired`、`expiring`、`valid`、`missing`；到期当天至未来 30 天（含两端）为临期，早于当天为过期。冻结停用供应商不计入逾期跟进。

库存查询的 `only_qualified` 默认为 `false`，因此可能包含未准入供应商及暂停供货物料；显式传 `true` 时仅返回「合格准入」供应商，且排除「暂停供货」物料。专项物料交期为空时回退到供应商默认交期，两者都未维护时返回 `null`。同时传 `sku` 和 `keyword` 时两项条件均需满足。

预警接口返回 `overdue`、`qualification_expiring`、`qualification_expired` 和 `tight_inventory` 四组列表；`expire_days` 默认 30，可设为 0–365。看板接口仅允许董事长、总经理和采购总监访问，返回 `total`、`qualified_count`、`a_grade_ratio`、`estimated_annual_amount`、资质/库存预警计数及 `by_type`、`by_stage`、`by_grade` 分组；`a_grade_ratio` 为 0–1 比例。

新建供应商必填 `supplier_name`、`supplier_type`、`contact_name`、`contact_info`、`source_channel`。默认等级为「待评估」、阶段为「初次寻源」；`need_support=true` 时需提供非空 `support_detail`。采购专员默认归属本人；总经理创建时须显式指定有效采购人员的 `owner_id`。负责人、协作人和支持人的角色及状态均在服务端校验。

## 权限与脱敏

- 董事长可查看、导出、追加批示和冻结停用；不能新建、常规编辑或转派。总经理可管理全公司业务。
- 采购总监可管理本部门供应商，并查看本部门审计和汇总。所有列表、库存、预警和统计先限定可见范围。
- 采购专员只可编辑本人主档和物料；网页端可查看及跟进协作记录，但隐藏协作记录的商业敏感字段。`ai_skill` 来源进一步限制为本人记录。
- 质检/法务仅可查看需支持且指派本人的记录、追加评审反馈；不能编辑主档、库存或推进阶段。
- 业务员与市场人员只读；供应商名称、合作阶段、参考库存、MOQ 和交期可见。底价 `unit_cost`、账期 `payment_terms`、年采额 `estimated_annual_amount`、联系方式 `contact_info`、备注 `remark` 等敏感字段直接省略。
- 系统管理员可查看审计，无供应商业务访问和写入权限。所有角色均无物理删除 API。

采购专员与所有 `ai_skill` 请求均禁止置为 `冻结停用`，包括通过新建、主档编辑或跟进的 `stage_after` 间接变更。写入模型拒绝未声明字段，负责人/协作人须走单独转派接口。

查重命中权限外记录时只返回 `restricted_match` 提示，不返回记录 ID、名称、负责人、联系方式或命中数量。CSV 导出限董事长、总经理和采购总监，沿用访问范围与脱敏策略；所有单元格执行公式注入防护，文件包含 UTF-8 BOM。

每次业务变更与审计在同一事务提交。审计保存操作人、`web`/`ai_skill` 来源、操作目标及 `changes_json` 字段前后值；库存维护及跟进回写同样留痕。

## 数据与测试

种子数据包含 10 名员工、5 类共 150 家虚构供应商（每类 30 家）、450 条供货目录和 600 条考察跟进。初始化当天有 29 家资质预警、79 条低库存和 26 家逾期跟进。保留跨部门协作、支持指派、资质到期边界和查重样本，联系方式继续使用星号遮挡的号码和保留域名。

```powershell
.\.venv\Scripts\python -m pytest -q
```

测试覆盖角色边界、部门和本人隔离、查询脱敏、查重防泄密、资质预警、库存交期回退、CSV 公式防护、审计 Diff、AI 冻结拦截及种子幂等性。测试使用独立临时数据库，不改动演示数据库。

阶段 1 验证为 **158 passed，0 failed**；阶段 2 新增 45 项 CLI/打包测试后，全量验证为 **203 passed，0 failed**。完整记录见 [阶段 1 验证摘要](docs/STAGE1_VALIDATION.md) 和 [阶段 2 验证摘要](docs/STAGE2_VALIDATION.md)。已保存后端验证环境的依赖快照 `backend/requirements.lock.txt`，需要复现相同版本时可用其替换安装命令中的 `requirements.txt`；客户端 CLI 本身不需要这些依赖。

```text
backend/
  api/          HTTP 路由与请求依赖
  core/         配置、数据库、统一权限与脱敏策略
  models/       SQLAlchemy 五张业务表及枚举
  schemas/      Pydantic 写入契约与输入校验
  services/     查询、业务变更、序列化和审计
  tests/        pytest 回归用例
  seed_data.py  幂等演示数据初始化
```
