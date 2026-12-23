# UI 文案与视觉净化验收

## 企业级 B2B 视觉与交互重构

本轮统一 `src/styles.css` 的颜色、字体、边框、圆角和密度变量；品牌色采用 `#0F766E`。导航为 216px、顶栏 52px、菜单 36px。KPI 收拢为单行细框指标栏，移除装饰图标；表格使用 44px 行高，数字右对齐、日期和编码使用等宽数字，SKU 使用等宽字体。详情键值网格、供货目录和审计 Diff 同步收紧；页面无渐变、玻璃效果或投影，弹层仅使用轻微阴影。

| 本轮验证 | 结果 |
| --- | --- |
| `npm run build` | **0 错误，0 警告**；611 个模块 |
| 全量 pytest | **203 passed，0 failed，95.36 秒** |
| 样式变量及几何检查 | 全部变量精确匹配；侧栏 216px / 顶栏 52px / 菜单 36px / 筛选控件 32px |
| 表格密度 | 供应商列表与供货库存行高均为 44px |
| 视觉禁令检查 | 无渐变、背景模糊、页面阴影、KPI 图标或超限容器圆角 |
| 角色切换 | 采购、业务员、质检、董事长、管理员权限及脱敏检查通过 |
| 核心操作 | 查重与新建、跟进阶段同步、物料新增修改、交期回退、主档编辑、审计 Diff、筛选分页、CSV 导出、负责人转派及确认冻结通过 |
| 窄屏与弹层 | 390px 无页面横向溢出；嵌套弹窗关闭后滚动与焦点恢复正常 |
| 浏览器控制台 | 0 错误，0 警告 |

新增只读视觉检查脚本 `tests/browser-design-check.js`。写入流程仅使用临时数据库及 8002/5175 测试服务；日常 8001 服务数据未修改。修复了原有物料维护入口缺少编辑表单的问题，沿用现有保存方法、校验、API 和权限判断。

本轮未修改后端代码、API 契约、数据库表结构、RBAC 或业务员底价脱敏逻辑，未执行 Git push。pytest 仍包含原有第三方 Starlette/httpx 弃用提示。

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-design open http://127.0.0.1:5174
npx --yes --package @playwright/cli playwright-cli -s=srm-design snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-design run-code --filename frontend/tests/browser-design-check.js
```

## 前一轮文案净化

页面标题统一为「供应商管理系统」，品牌统一为「供应商管理」。账号菜单显示姓名和职务，保留切换交互；不在菜单正文展示员工编号。账户展示层统一处理名称尾部注记。

已移除环境标签、分隔线、身份小字、权限范围标记、侧栏说明卡片、版本标记、页脚说明和 KPI 小批注。图表、审计与弹窗删除重复解释，保留校验、查重、冻结确认和必要空状态。

## 验证结果

| 检查 | 结果 |
| --- | --- |
| `npm run build` | 0 错误，0 警告；611 个模块 |
| 全量 `python -m pytest -q` | **203 passed，0 failed，61.10 秒** |
| `index.html`、`src/` 文案扫描 | 指定演示及工程语气关键词无残留 |
| 只读浏览器验收 | 标题、品牌、账号菜单、五类角色操作及 390px 布局通过 |
| 浏览器控制台 | 0 错误，0 警告 |
| 后端变更检查 | API 契约、数据库结构与 RBAC 无改动 |

pytest 输出仍有原有的第三方 Starlette/httpx 弃用提示，不影响通过结果。浏览器脚本已同步账号菜单和查重提示的新文案。实际供应商档案与历史跟进内容保持原始业务数据，未通过文案替换伪造记录。

只读复验：先打开页面并获取快照，再执行：

```powershell
npx --yes --package @playwright/cli playwright-cli -s=srm-copy open http://127.0.0.1:5174
npx --yes --package @playwright/cli playwright-cli -s=srm-copy snapshot
npx --yes --package @playwright/cli playwright-cli -s=srm-copy run-code --filename frontend/tests/browser-copy-check.js
```

本轮未执行 Git push。
