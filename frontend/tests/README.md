# 浏览器验收

使用真实浏览器与一次性的 SRM 后端验证页面操作。不要对日常使用的 8001 服务执行本页写入步骤。测试后端使用临时数据库，退出即清理，不访问 `backend/data/srm.db`。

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

该脚本只切换账号和读取页面，检查标题、品牌、七名员工、负责人选项和窄屏布局。

企业工作台的视觉密度与样式变量可用下列只读脚本复验（建议桌面视窗）：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-copy snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-copy run-code --filename frontend/tests/browser-design-check.js
```

脚本检查全局颜色变量、导航/顶栏/控件尺寸、42–44px 表格行、单行 KPI 与单行筛选栏、无渐变/玻璃/页面阴影、库存数字右对齐与等宽数字，并切换总负责人和 AI 专家验证底价与操作权限。只读取页面，不新增、编辑、导出或冻结业务数据。

导航与库存台账的只读验收：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-copy run-code --filename frontend/tests/browser-navigation-check.js
```

脚本以 HTTP 返回的授权数据为基准，检查单模块侧栏、三大板块、六阶段图表、板块倒序、资质状态顺序与并集、物料库存台账多选。旧预警导航和旧阶段应从页面消失。

范围内交叉筛选的 CSV 下载可运行 `browser-export-check.js`，覆盖准入推进板块的阶段、临期/过期并集、类别与多等级、逾期组合筛选，以总负责人账号的现有 HTTP 查询结果为基准验证下载范围、BOM、业务编码去重及公式防护，不修改供应商。分页与筛选的数据边界、隐藏联系人不可搜索及 CSV 合并的引号/换行/公式防护可直接运行：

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
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance run-code --filename frontend/tests/browser-service-attachments.js
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance console error
```

写入脚本要求后端响应包含 `X-SRM-Test-Database: ephemeral`。`browser-create.js` 创建测试供应商，`browser-workflows.js` 验证跟进、供货、编辑与审计，管理脚本覆盖转派和软冻结。`browser-service-attachments.js` 覆盖新建暂存多附件、部分上传失败后补传、下载权限、自定义二级分类、完成时间指标和库存 CSV 公式防护。运行前先启动临时后端及代理前端并获取页面快照。导出和截图保存到 `output/playwright/`。

## 通用模板验收

临时后端可加 `--general-template`，将隔离库切换到通用企业模板。用原代理配置打开 5175 后运行 `frontend/tests/browser-general-template.js`，检查模板品牌、板块流转、自定义主档字段和功能开关。

## 场景与通过条件

| 场景 | 操作 | 通过条件 |
| --- | --- | --- |
| 总负责人 | 切换 EMP002、EMP003，对照三大板块、台账、附件和审计 | 两者均可管理全公司，并可在 Web 分派及冻结 |
| 板块与排序 | 在总览点选阶段，追加跟进并改变阶段 | 打开正确板块，最近跟进置顶，无跟进时按建档时间排，改阶段后自动流转 |
| 多选 | 联合勾选类别、阶段、等级、有效期、负责人或物料状态后重置 | 同字段取并集，不同字段相交，重置回当前板块第一页 |
| 分页 | 切换页码和每页条数 | 列表及台账不重复，切换筛选后回到第一页 |
| AI 专家 | 切换 EMP004、EMP005、EMP006、EMP011，检查同事及本人记录 | 基础库存、MOQ、时效共享，商业敏感字段与附件依负责人权限访问，无转派、冻结、导出或审计入口 |
| 新建与编辑 | 用唯一名称和联系方式创建档案并维护供货项 | 可查重，保存后列表、详情及审计同步更新 |
| 附件和服务字段 | 创建服务外包档案、上传附件并填入自定义完成时间指标 | 部分失败可补传，未授权账号不可下载，自定义分类可筛选，CSV 转义公式 |
| 身份切换 | 打开敏感详情后快速切换专家、总负责人和管理员 | 旧详情、弹窗及待处理请求清空，新身份页面不显示旧数据 |
| 系统管理员 | 切换 EMP010，查询风险与合格板块及审计 | 前三个阶段不可见，授权范围内底价明文，可下载附件、追加跟进、只读查询审计 |
| CSV 导出 | 总负责人在多个筛选条件下导出 | 内容符合筛选，具有 UTF-8 BOM 和防公式注入处理 |
| 空状态与失败 | 搜索不存在名称；临时停止测试后端后刷新总览/库存或重新加载页面 | 显示清晰空状态或错误及重试；不把旧成功数据当新结果 |
| 控制台与布局 | 检查桌面和窄屏，记录截图 | 无运行时错误；内容可滚动，弹窗按钮可达，正文 14px，辅助文字不小于 12px |

检查完毕关闭命名浏览器会话，并停止两个测试服务：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-acceptance close
```

后端停止后临时数据库自动删除。前端写入行为的最后权限依据仍为后端，按钮隐藏只是界面表达。
