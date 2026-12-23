# 浏览器验收

使用真实浏览器与一次性的 SRM 后端验证页面操作。不要对日常使用的 8001 服务执行本页写入步骤。测试后端使用临时数据库，退出即清理，不访问 `backend/srm.db`。

## 准备独立服务

在项目根目录打开第一个 PowerShell 终端：

```powershell
.\.venv\Scripts\python .\frontend\tests\serve_backend.py
```

第二个终端启动独立测试前端（代理必须指向 8002）：

```powershell
$env:VITE_API_PROXY_TARGET = 'http://127.0.0.1:8002'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5175
```

先确认网页的请求代理使用 8002，再进行新建、跟进、库存维护或转派。不要同时打开其他自动化操作者控制同一个浏览器会话。

## Playwright CLI 操作

需要 Node.js/npm 的 `npx`。使用独立命名会话，并在导航、弹窗和身份切换后重新获取快照。页面引用如 `e12` 只对最近快照有效；从新快照读取实际引用，不直接沿用旧编号。

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance open http://127.0.0.1:5175
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance snapshot
```

按实际快照中的元素引用运行 `select`、`click`、`fill`、`check` 或 `press`。每组操作完成后用 `snapshot` 核对结果；需要证据时用 `screenshot`，制品保存到项目 `output/playwright/`。辅助检查用 `console error` 和 `requests`；检查某次请求时从 `requests` 获取编号，再用 `request` 查看请求头与响应。

账号选择器的无障碍名称为「账号菜单」，显示姓名和职务；选项值仍为员工工号。只读文案验收可直接对正常工作台运行：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-copy open http://127.0.0.1:5174
npx --yes --package @playwright/cli playwright-cli -s=srm-copy snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-copy run-code --filename frontend/tests/browser-copy-check.js
npx --yes --package @playwright/cli playwright-cli -s=srm-copy console error
```

该脚本只切换账号和读取页面，不写业务数据；检查标题、品牌、账号名称、精简提示、五类角色按钮和窄屏布局。供应商名称、时间轴内容属于服务端业务数据，不通过更改显示文本伪装成正式数据，也不纳入静态界面文案断言。

企业工作台的视觉密度与样式变量可用下列只读脚本复验（建议桌面视窗）：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-copy snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-copy run-code --filename frontend/tests/browser-design-check.js
```

脚本检查全局颜色变量、导航/顶栏/控件尺寸、42–44px 表格行、单行 KPI 与单行筛选栏、无渐变/玻璃/页面阴影、库存数字右对齐与等宽数字，并切换采购和业务账号验证底价与操作权限。只读取页面，不新增、编辑、导出或冻结业务数据。

导航与库存台账的只读验收：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-copy run-code --filename frontend/tests/browser-navigation-check.js
```

脚本以现有 HTTP 接口返回的授权数据为基准，验证三组导航、分类树、总览和名录分离、真实漏斗点击、资质临期/过期并集及预警角标。左侧类别、资质和逾期范围分别与右侧关键词、阶段、等级、负责人、需支持交叉筛选，重置后保留原范围、导航高亮、面包屑与角标。库存同样验证低库存范围内即时搜索及重置保范围，以及全量库存分页、SKU 搜索、供应商抽屉、采购与业务员底价边界。另检查台账 42–44px 行高、等宽右对齐数字、234px / 60px 侧栏、折叠浮层与管理员审计入口；结束后恢复账号、窗口尺寸和侧栏偏好。

范围内交叉筛选的 CSV 下载可运行 `browser-export-check.js`，覆盖全部供应商的单阶段筛选、资质临期/过期并集内阶段筛选、类别内等级筛选、逾期内阶段筛选，以采购账号的现有 HTTP 查询结果为基准验证下载范围、BOM、业务编码去重及公式防护，不修改供应商。分页与筛选的数据边界、隐藏联系人不可搜索及 CSV 合并的引号/换行/公式防护可直接运行：

```powershell
node frontend/tests/data-helpers-check.mjs
```

也可按顺序运行已验证的浏览器流程脚本（仍通过 Playwright CLI 执行，不使用项目外真实库）：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance run-code --filename frontend/tests/browser-create.js
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance run-code --filename frontend/tests/browser-workflows.js
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance run-code --filename frontend/tests/browser-permissions.js
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance run-code --filename frontend/tests/browser-final-check.js
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance run-code --filename frontend/tests/browser-management.js
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance console error
```

其中写入流程要求后端响应包含 `X-SRM-Test-Database: ephemeral`，误连日常后端会拒绝运行。`browser-create.js` 创建测试供应商，`browser-workflows.js` 在其抽屉内验证跟进、物料、编辑与审计；管理流程再验证转派和软冻结。脚本运行前须先启动本页临时后端、5175 前端并获取页面快照。导出和截图保存到 `output/playwright/`。

## 场景与通过条件

| 场景 | 操作 | 通过条件 |
| --- | --- | --- |
| 采购总监 | 切换 EMP003，查看首页与第一家详情 | 仅本部门供应商；显示看板、年采额、底价、导出和新建；不出现第二部门供应商 |
| 范围与筛选 | 左侧切换类别，右侧调整关键词、阶段、等级或负责人 | 控件即时生效，行内容为当前范围内交集；筛选回第一页且导航高亮与面包屑保持原范围 |
| 预警与重置 | 左侧进入逾期/资质预警，右侧筛选需支持，再重置 | 重置清空右侧条件并回到第一页，保留左侧范围、面包屑与原有预警角标 |
| 低库存范围 | 左侧进入低库存预警，按 SKU 搜索后重置，再进入完整台账 | 搜索与重置均保留低库存范围；完整台账恢复授权全量记录 |
| 分页 | 切换页码和每页条数 | 列表不重复；总数稳定；切换筛选后不留空的旧页码 |
| 新建查重 | 填写现有供应商名称或联系方式后保存 | 显示查重结果；权限外仅通用提示，不含名称、编码或联系人；精确重复最终不能保存 |
| 新建主档 | 用唯一名称与 `example.invalid` 联系方式创建供应商 | 保存生成唯一编码；列表可搜到；详情字段与输入相符 |
| 编辑主档 | 修改交期或备注，再保存 | 修改成功，列表和详情刷新；审计记录显示正确字段前后值 |
| 供货维护 | 打开供货目录，新增唯一 SKU，再修改库存和交期 | 库存非负，MOQ 正整数，未填交期回退到主档；保存立即反映在目录 |
| 跟进记录 | 增加一条电话跟进，写下计划日期 | 最新记录位于时间轴顶部；主档日期同步；刷新后仍保留 |
| 采购专员 | 切换 EMP004，查看本人及协作供应商 | 本人可编辑、维护库存；协作仅可查看和跟进且隐藏底价等敏感信息；没有冻结、转派、导出或审计入口 |
| 质检支持 | 切换 EMP006，打开被指派的需支持供应商 | 仅指定记录可见；可追加评审反馈；不能改主档、库存或阶段 |
| 董事长 | 切换 EMP001 | 可看全量、导出、审计、追加批示；无新建、常规编辑、转派、库存维护入口 |
| 一线业务员 | 切换 EMP008，查看列表与供货目录 | 可见名称、阶段、库存、MOQ、交期；无底价、账期、年采额、联系方式、备注及任何写入入口 |
| 身份切换 | 总监打开敏感详情后立即切业务员，快速反复切换 | 旧详情/弹窗清空，旧请求不能覆盖新身份数据；页面与网络响应均不泄露原身份数据 |
| 系统管理员 | 切换 EMP010 | 仅审计可用，业务列表、看板和写入入口不可用 |
| CSV 导出 | 总监按类别筛选后导出；查看下载内容 | 行数/范围符合筛选，UTF-8 BOM；危险公式内容以单引号处理；业务员无导出入口 |
| 空状态与失败 | 搜索不存在名称；临时停止测试后端后刷新总览/库存或重新加载页面 | 显示清晰空状态或错误及重试；不把旧成功数据当新结果 |
| 控制台与布局 | 检查桌面和窄屏，记录截图 | 无运行时错误；内容可滚动，弹窗按钮可达，正文 14px，辅助文字不小于 12px |

检查完毕关闭命名浏览器会话，并停止两个测试服务：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance close
```

后端停止后临时数据库自动删除。前端写入行为的最后权限依据仍为后端，按钮隐藏只是界面表达。
