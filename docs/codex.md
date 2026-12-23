# 独立供应商管理系统（SRM）Codex 协作开发指南

本指南面向**完全独立的 SRM 仓库**（与 `C:\Users\Lenovo\Desktop\客户管理` 物理隔离，运行在后端 `:8001` 与前端 `:5174`），按 5 个阶段逐步派活给 Codex，每完成一阶段验收一次。

---

## 阶段 0：初始化独立工作目录（5 分钟）

在 PowerShell 执行以下命令，创建独立目录并初始化 Git 仓库（不动原 `客户管理` 目录）：

```powershell
mkdir "C:\Users\Lenovo\Desktop\供应商管理\docs" -Force
cd "C:\Users\Lenovo\Desktop\供应商管理"
git init -b main
```

随后将三份文档保存至 `C:\Users\Lenovo\Desktop\供应商管理\docs\`：
* `docs/SRM_PRD.md`
* `docs/SRM_Architecture.md`
* `docs/SRM_Codex_Guide.md`

---

## 阶段 1：独立后端底座 + 供货库存表 + RBAC 脱敏 + 测试（核心）

### 发给 Codex 的指令（直接复制）：
```text
请在当前独立目录 `C:\Users\Lenovo\Desktop\供应商管理` 中阅读 `docs/SRM_PRD.md` 和 `docs/SRM_Architecture.md`。
现在进入【阶段 1：独立 SRM 后端与权限底座开发】，暂不写前端，暂勿自动 git push：

1. 在 `backend/` 下搭建解耦的 FastAPI 目录结构（`api/`、`core/`、`services/`、`models/`、`schemas/`、`tests/`），服务默认端口通过 `.env` 配置为 `8001`（提供 `.env.example`，禁止硬编码）。
2. 使用 SQLite（`srm.db`）+ SQLAlchemy 建表：
   - `users`：独立用户表，但员工工号（如 `EMP001`~`EMP010`）与角色体系对齐 CRM 规范（含董事长、总经理、采购总监、采购专员 `buyer`、质检/法务支持、一线业务员、系统管理员）。
   - `suppliers`：含唯一业务编码 `supplier_code`（`SUP-2026-xxxx`）及 PRD 第三章全部字段。
   - `supplier_items`：供应商供货目录与参考库存表（`sku_code`、`item_name`、`spec`、`available_stock`、`moq`、`lead_time_days`、`unit_cost`、`status`）。
   - `supplier_followups`：考察与沟通时间轴表。
   - `audit_logs`：记录 `client_source`（`web` / `ai_skill`）与 `changes_json` 字段 Diff。
3. 编写幂等的 `seed_data.py`：初始化 10 名多角色员工、40 家涵盖 5 大类别的脱敏供应商、100+ 条 `supplier_items`（包含 `SKU-A100`、`SKU-B200` 等标准编码及“紧张预警”样本）与 120+ 条考察跟进记录（含逾期跟进、资质 30 天内临期/过期、需支持及查重测试样本）。
4. 在 `core/` 实现统一 RBAC 权限与双向脱敏引擎（解析请求头 `X-User-Id` 与 `X-Client-Source`）：
   - 实现供应商列表/分页/筛选/看板汇总、查重（权限外防泄密）、新建、编辑（Diff 留痕）、状态流转（采购专员与 `ai_skill` 禁止置为 `冻结停用`）、负责人转派、新增跟进、供货库存维护、按 SKU/品名查库存接口（`GET /api/suppliers/inventory`）、合规 CSV 导出（UTF-8 BOM + 公式注入防护）。
   - 严禁提供物理删除接口。
   - 严格落实脱敏：一线业务员调用列表与查库存接口时，可见供应商名称、合作状态、参考库存 `available_stock`、MOQ 与交期，但必须隐藏 `unit_cost`、`payment_terms`、`estimated_annual_amount`、`contact_info` 与 `remark`，且禁止任何写操作（返回 403）。
5. 编写 `tests/test_srm.py` 覆盖上述所有权限边界、查库存脱敏、查重防泄密、资质预警、CSV 防注入、审计 Diff 与 AI 拦截逻辑，运行 `pytest` 确保 100% 通过后汇报摘要。
```

### 你需要配合验收：
* 确认 `pytest` 全部绿色 `PASSED`。
* 启动后端 `uvicorn app.main:app --reload --port 8001`，访问 `http://127.0.0.1:8001/docs`，确认接口正常且无物理 `DELETE` 接口。

---

## 阶段 2：封装独立 `srm-skill`（HTTP CLI）与双 Skill 协同验证

### 发给 Codex 的指令（直接复制）：
```text
阶段 1 后端与测试已验收通过。现在进入【阶段 2：独立 srm-skill 封装】，暂勿自动 git push：

1. 在 `skill/`（并打包输出至 `dist/srm-skill.zip`）下编写跨机 HTTP CLI 工具 `srm_query.py`，默认请求地址读取环境变量 `SRM_API_BASE`（默认 `http://127.0.0.1:8001`），强制透传 `X-User-Id` 与 `X-Client-Source: ai_skill`，严禁直连 SQLite。
2. 实现 PRD 第五章定义的 7 个子命令：`search-suppliers`、`check-inventory`、`get-supplier-detail`、`get-supplier-alerts`、`get-supplier-summary`、`add-supplier-followup`、`update-supplier-stage`。
3. 编写 `SKILL.md`：明确“先给结论、精简 5–6 列 Markdown 表格、风险高亮、禁止停用与删除”规范，并特别注明当用户询问某产品/SKU 的供货库存与交期时，优先调用 `check-inventory`。
4. 编写测试脚本分别模拟「采购总监」和「一线业务员」通过 CLI 调用 `check-inventory --sku SKU-A100`，验证业务员能拿到参考库存与交期但看不到 `unit_cost` 底价。
```

### 你需要配合验收：
* 同时启动 CRM（`:8000`）和 SRM（`:8001`），将 `crm-skill` 和 `srm-skill` 都挂进 AI 助理。
* 实测跨系统提问：*“帮我查一下 SKU-A100 在合格供应商那边还有多少库存、最快几天交货？”*，以及切换业务员身份确认不泄露采购底价。

---

## 阶段 3：独立 Vue 3 前端工作台（`:5174`）

### 发给 Codex 的指令（直接复制）：
```text
阶段 2 已验收通过。现在进入【阶段 3：独立 Vue 3 前端开发】，暂勿自动 git push：

1. 在 `frontend/` 初始化 Vue 3 + Vite + ECharts 项目，配置开发端口为 `5174`，API 代理指向 `http://127.0.0.1:8001`。
2. 实现 4 个核心区域：
   - 顶部 KPI 卡片与 ECharts 看板（准入阶段漏斗 + 类别/等级分布，无权限角色自动隐藏年采总额）。
   - 供应商总览列表：类别 Tab、高频筛选栏 + 一键重置筛选、快捷过滤（逾期跟进/资质临期/需支持）、分页、权限受控的 CSV 导出按钮。
   - 新建/编辑弹窗：提交前接入查重提醒（权限外防泄密提示）；无写权限角色自动隐藏写入按钮。
   - 右侧详情抽屉：包含「考察时间轴」与「供货库存目录」双 Tab（支持查看/维护 `supplier_items`，业务员仅只读且隐藏采购底价）。
3. 顶部实现「演示身份切换器」（董事长、采购总监、采购专员、质检支持、一线业务员）及独立「审计日志」视图。
4. UI 强约束：对齐简洁商务风；正文字号 14px，辅助标签 >= 12px，按钮与表头 2–4 字，严禁出现大段 AI 欢迎语或解释性废话。
5. 执行 `npm run build` 确保编译零报错。
```

### 你需要配合验收：
* 打开 `http://localhost:5174`，依次切换「采购总监」「采购专员」「一线业务员」，核对供货库存底价脱敏、停用按钮隐藏与 CSV 导出权限。

---

## 阶段 4：全量回归与独立 GitHub 仓库上库（`v1.0-srm`）

### 发给 Codex 的指令（直接复制）：
```text
前后端与 Skill 均已验收通过。现在进入【阶段 4：回归测试与文档收尾】，暂勿自动 git push：

1. 运行全量 `pytest`、前端 `npm run build` 与 `dist/srm-skill.zip` 完整性校验。
2. 生成清晰的 `README.md`，包含：双系统解耦架构图、`:8001`/`:5174` 本地启动命令、演示账号说明、`pytest` 测试汇总，以及与 `crm1.0` 双 Skill 协同使用说明。
3. 检查 `.gitignore`，确保 `.env`、`*.db`、`*.sqlite3`、`node_modules`、`__pycache__` 不会被提交，完成本地规范化 commit。
```

### 你最终执行的独立推送命令（在 GitHub 新建 `srm1.0` 空仓库后运行）：
```powershell
git remote add origin git@github.com:zhangshaomo666-sudo/srm1.0.git
git push -u origin main
git tag -a v1.0-srm -m "Standalone decoupled SRM baseline with inventory and AI skill"
git push origin v1.0-srm
```