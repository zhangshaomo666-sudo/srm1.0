# 供应商管理前端

Vue 3 + Vite + ECharts 工作台，通过 HTTP 对接 SRM API。开发端口为 `5174`，开发代理把 `/api` 转发到 `http://127.0.0.1:8001`。权限和脱敏以后端响应为准。

界面沿用紧凑 B2B 工作台布局，采用 TsingWin 紫 `#6A1B9A`、微薰衣草底色 `#F6F4FA`、`#EAE6F2` 细边框及 8px 圆角，设计变量集中在 `src/styles.css`。单模块侧栏与工作区页签分离，顶栏 52px，表格行高 44px。供应商名录为操作列保留固定宽度，数值列右对齐并使用等宽数字。验收结果见 [VALIDATION.md](VALIDATION.md)。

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

- 顶部账号菜单展示两位总负责人、四位 AI 专家和系统管理员。切换账号时中止旧请求，清空上一身份的页面与弹窗状态。
- 供应商总览沿用现有 KPI、阶段条形图与类别/等级分布。图表可打开对应板块，库存紧张指标直达筛选后的台账。
- 准入推进中、合格供应商池、风险与停用池各自展示阶段范围内的档案。按最近跟进或建档时间倒序，阶段变更后刷新并切换板块。
- 名录和库存支持类别、二级分类、阶段、资质、物料状态、负责人等多选条件。资质顺序固定为「有效、即将到期、已过期、待完善」。CSV 导出沿用当前筛选。
- 供应商表单提交前查重，详情包含考察时间轴、分类目录和资格附件。硬件设备使用设备目录，服务外包显示完成时间指标与二级分类，支持「知识产权」和自定义类别。
- AI 专家的同事记录共享基础信息，敏感字段和附件依归属独立判定。系统管理员可查准入后资料、跟进、下载资格附件。审计入口仅对两位总负责人和系统管理员显示。底价、写入及下载权限由 API 校验。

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

- `browser-navigation-check.js`、`browser-design-check.js`、`browser-copy-check.js` 检查导航、6 阶段图表、资质多选、布局和文案。
- `browser-create.js`、`browser-workflows.js`、`browser-management.js` 依次验证建档查重、跟进、库存维护、审计、分派和 Web 冻结。
- `browser-permissions.js`、`browser-final-check.js`、`browser-service-attachments.js` 覆盖身份切换、敏感数据隔离、附件和目录。
- `browser-export-check.js` 对照 API 检查多选条件与 CSV 防公式注入。

这些脚本只应指向 8002 临时后端。测试后端通过 `X-SRM-Test-Database` 保护请求上下文；不要把该测试头带到日常或生产服务，也不要用浏览器测试服务的数据库文件。完整场景表和服务清理方式见 [浏览器验收说明](tests/README.md)。

验收完成后关闭浏览器会话，并停止两个临时服务：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance close
```

## 构建验证

```powershell
npm --prefix frontend run build
node frontend/tests/data-helpers-check.mjs
```

构建产物写入 `frontend/dist/`。阶段 3 的前端不包含数据库、后端凭据或 Skill 运行时；部署时只发布静态资源，并由同源网关提供 `/api` 路由。
