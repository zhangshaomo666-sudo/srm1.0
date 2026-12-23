# SRM 前端工作台

独立 Vue 3 + Vite + ECharts 工作台，对接阶段 1 的 SRM API。开发端口为 `5174`，开发代理把 `/api` 转发到 `http://127.0.0.1:8001`。前端只通过 HTTP 请求后端，权限和脱敏仍以后端响应为准。

界面采用紧凑 B2B 工作台布局，设计变量集中在 `src/styles.css`：工业深青 `#0F766E`、统一 `#E5E7EB` 细边框、6px 控件圆角和 8px 容器圆角。导航 216px、顶栏 52px、表格行高 44px；数值列右对齐，库存、MOQ、交期、金额及编码使用等宽数字。验收结果见 [VALIDATION.md](VALIDATION.md)。

## 安装与启动

在项目根目录执行：

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

也可以直接进入 `frontend/` 后执行 `npm ci`、`npm run dev`。可复制 `frontend/.env.example` 为本地环境配置：

```dotenv
VITE_PORT=5174
VITE_API_PROXY_TARGET=http://127.0.0.1:8001
```

`VITE_API_PROXY_TARGET` 只影响 Vite 开发服务器。生产构建后运行：

```powershell
npm --prefix frontend run build
npm --prefix frontend run preview
```

`vite preview` 只提供静态文件，不自带 `/api` 代理；生产环境必须由同源反向代理（或网关）把 `/api` 转到 SRM 后端，并按部署环境配置可信身份。不要把开发代理配置当作生产认证或授权方案。

## 页面功能

- 顶部身份切换器用于本地演示 `EMP001`–`EMP010`。切换身份会中止旧请求并清理列表、看板、详情、表单和审计状态，防止旧身份数据覆盖新身份界面。
- 董事长、总经理和采购总监可查看 ECharts 准入阶段、类别/等级分布及预估年采额。业务员、市场、采购专员和支持角色不请求受限 summary，只显示当前可见列表与预警范围的局部 KPI，因此不会显示年采额。
- 供应商名录支持类别 Tab、阶段/等级/负责人筛选、逾期跟进/资质临期/需支持快捷筛选、一键重置、分页和权限受控 CSV 导出。
- 新建和编辑表单保存前调用查重接口。权限外命中只显示通用受限提示；后端仍会拒绝精确重复。表单根据角色隐藏负责人转派、冻结、库存和其他写入入口。
- 详情抽屉提供考察时间轴和供货目录。采购负责人可维护本人供应商的物料；协作采购员可跟进但看到脱敏字段；业务员只读库存、MOQ 和交期，采购底价等字段由后端直接省略。
- 高层、采购总监和系统管理员可进入审计日志；日志展示来源、操作和字段前后 Diff，不允许修改或删除历史。

角色边界与当前后端保持一致：采购专员 AI/网页范围、支持人员指派范围、冻结停用限制以及无物理删除规则都由 API 再次校验。身份切换器是演示入口，不是生产认证；生产部署应沿用可信身份提供方和后端的安全请求头策略。

## 浏览器验收

浏览器验收使用临时后端和临时数据库，避免对日常 8001 服务写入。第一个终端启动测试后端（默认 8002）：

```powershell
.\.venv\Scripts\python .\frontend\tests\serve_backend.py
```

第二个终端启动前端（测试端口 5175，代理指向 8002）：

```powershell
$env:VITE_API_PROXY_TARGET = 'http://127.0.0.1:8002'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5175
```

使用命名 Playwright CLI 会话，所有操作前后重新获取 snapshot：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance open http://127.0.0.1:5175
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance snapshot
```

按以下顺序执行 `frontend/tests/` 中的 CLI `run-code` 脚本，每个脚本结束后重新 snapshot：

1. `browser-create.js`：采购总监新建、查重和保存唯一供应商。
2. `browser-workflows.js`：详情、跟进、库存维护、分页、筛选和 CSV 流程。
3. `browser-permissions.js`：业务员、采购专员、质检支持、董事长和系统管理员的按钮与字段边界。
4. `browser-final-check.js`：身份快速切换、旧请求隔离、空状态、窄屏布局、控制台错误和网络请求头。

这些脚本只应指向 8002 临时后端。测试后端通过 `X-SRM-Test-Database` 保护请求上下文；不要把该测试头带到日常或生产服务，也不要用浏览器测试服务的数据库文件。完整场景表和服务清理方式见 [浏览器验收说明](tests/README.md)。

验收完成后关闭浏览器会话，并停止两个临时服务：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance close
```

## 构建验证

```powershell
npm --prefix frontend run build
```

构建产物写入 `frontend/dist/`。阶段 3 的前端不包含数据库、后端凭据或 Skill 运行时；部署时只发布静态资源，并由同源网关提供 `/api` 路由。
