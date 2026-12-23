# UI 文案与视觉净化验收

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
