# 阶段 2 验证摘要

独立项目：`C:\Users\Lenovo\Desktop\供应商管理`。已完成 HTTP CLI、Skill 指令、可复现 ZIP 打包和跨角色验收。本阶段未修改后端业务代码、未写前端、未安装至用户全局技能目录、未执行 Git push。

## 交付文件

| 文件 | 用途 |
| --- | --- |
| `skill/srm_query.py` | 仅依赖 Python 3.11+ 标准库的七命令 HTTP CLI |
| `skill/SKILL.md` | 库存查询优先、结论与表格输出、身份和写入边界 |
| `skill/references/cli.md` | 环境配置、参数、响应和示例 |
| `scripts/package_srm_skill.py` | 从明确的文件清单构建可复现 ZIP |
| `scripts/test_srm_skill_inventory.py` | 真正启动 CLI、只读对比采购总监和业务员 |
| `backend/tests/test_srm_skill.py` | 隔离 HTTP 服务与子进程回归测试 |
| `dist/srm-skill.zip` | 可解压后独立使用的技能包 |

包内仅有 `srm-skill/SKILL.md`、`srm-skill/srm_query.py`、`srm-skill/references/cli.md`。没有数据库、`.env`、后端代码或第三方依赖。当前包 SHA256：

```text
c451360a3e6e78559613b7cf3340c18db2d814bf8e6d148ef3952e53ad1f573a
```

## 验证结果

| 检查 | 实际结果 |
| --- | --- |
| 全量 `python -m pytest -q` | **203 passed，0 failed，56.14 秒** |
| 新增 CLI/打包套件 | **45 passed，0 failed** |
| Skill `quick_validate.py` | Skill is valid! |
| 后端依赖 `pip check` | No broken requirements found |
| ZIP 完整性与内容 | CRC 检查通过；三个文件逐字节与源文件一致 |
| 可复现构建 | 连续构建两个 ZIP 字节一致 |
| 脱离项目运行 | ZIP 解压到临时目录，`python -I -S` 成功运行帮助与 HTTP 库存查询 |
| 现有服务只读双角色验收 | 通过；采购总监 14 条，业务员 15 条合格 SKU-A100 来源 |

现有服务验收中，采购总监可见 `unit_cost`；业务员拥有相同来源的公开库存/交期数据，但所有层级均不含 `unit_cost`、`payment_terms`、`estimated_annual_amount`、`contact_info`、`remark`。数量不同是采购部门范围与销售名录范围不同，未通过换身份扩大范围。现有 8001 服务未被停止，未对其写入数据。

全量测试仍有 1 条阶段 1 已存在的第三方 Starlette/httpx 弃用提示，不影响结果。新增回归的所有写入均使用临时端口和临时 SQLite，不影响演示数据。

## 验证范围

- 七个命令映射真实 HTTP API，中文参数正确编码；`X-User-Id` 始终透传，来源固定为 `ai_skill`。
- 环境变量与命令行覆盖、子命令前后公共参数、必填身份、请求超时与参数约束。
- 名录与库存分页、跨页精确详情、同名歧义拒绝、最多五条近期跟进。
- 采购总监与业务员库存字段差异、AI 采购员仅本人范围、受限看板 403。
- 追加跟进与常规阶段变更产生 AI 来源审计；业务员写入拒绝；冻结与删除命令在发请求前拒绝。
- 网络超时、断流、错误状态、非法 JSON、非有限数字和错误分页均返回受控失败，不输出伪完整结果。
- 重定向不转发身份；写入失败不自动重试。
- 包内文件清单、无本地机密、可复现构建、无第三方依赖的异地目录执行。

另进行了真实只读技能任务验证：以 EMP008 查询 500 套 SKU-A100，先查库存，再查资质/跟进预警，保持身份并输出六列表格。基于实测完善了文档：`--only-qualified` 仅筛选准入阶段与供货状态，不保证资质未过期；提出供货建议前必须核对相关预警。

## 复验命令

在项目根目录执行：

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python scripts/package_srm_skill.py
.\.venv\Scripts\python scripts/test_srm_skill_inventory.py --api-base http://127.0.0.1:8001
```

最后一条需有已初始化的可访问 SRM 服务，只做查询。跨机器客户端应配置其可访问的 `SRM_API_BASE` 与当前员工的 `SRM_USER_ID`；本轮验证了独立解包运行，没有代替用户部署远程服务或安装全局 Skill。
