# SRM CLI 参数参考

`srm_query.py` 与 `SKILL.md` 位于同一目录。下列示例在该目录运行；其他目录使用脚本绝对路径。只需要 Python 3.11+ 和可访问的 SRM HTTP 服务。

## 配置与输出

```powershell
$env:SRM_API_BASE = 'http://127.0.0.1:8001'
# 仅使用当前用户已经确认的工号；此值不应由助理猜测或提升。
$env:SRM_USER_ID = 'EMP008'
python .\srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
```

远程部署将 `SRM_API_BASE` 改为服务实际地址。脚本不启动后端、不读取 `.env`、不连接 SQLite。示例身份 `EMP008` 为已知演示业务员，只用于当前确实采用该演示身份的会话。

| 通用参数 | 行为 |
| --- | --- |
| `--api-base URL` | 覆盖 `SRM_API_BASE`；默认 `http://127.0.0.1:8001` |
| `--user-id ID` | 覆盖 `SRM_USER_ID`；身份无默认值 |
| `--timeout SECONDS` | 每次 HTTP 请求超时；默认 15 秒，须为大于 0 且不超过 120 的有限数值 |

通用参数可放在子命令前或后。请求来源固定为 `ai_skill`，没有来源覆盖参数。脚本拒绝 URL 内嵌用户名密码、查询串、片段和重定向，避免身份被转发到其他地址。

成功：标准输出仅含 UTF-8 JSON，退出码 `0`。请求或业务失败：标准错误输出为 `{"error":{"code":"...","message":"..."}}`，可能包含 HTTP `status`，退出码 `1`。命令或参数错误退出码 `2`，通过 `--help` 查看用法。网络失败不会自动重试写入。

## 查询命令

```text
python srm_query.py search-suppliers --keyword 原料 --type 原材料 --stage 合格准入 --grade A级核心 --all
python srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
python srm_query.py check-inventory --keyword 标准组件 --only-qualified --all
python srm_query.py get-supplier-detail --code SUP-2026-0001
python srm_query.py get-supplier-detail --name 华东示例原料有限公司
python srm_query.py get-supplier-detail --supplier-id 1
python srm_query.py get-supplier-alerts --expire-days 30
python srm_query.py get-supplier-summary --dimension type
```

- `search-suppliers` 的筛选均可省略；`--type` 可选 `原材料`、`代工生产`、`物流仓储`、`耗材辅料`、`服务外包`。`--grade` 可选 `A级核心`、`B级常规`、`C级备选`、`待评估`。`--stage` 可用于查询冻结档案，但不能据此执行冻结。
- `check-inventory` 必须且只能传 `--sku` 或 `--keyword`。默认不限制阶段；`--only-qualified` 仅返回合格准入且未暂停供货的物料，**不会过滤资质过期或临期供应商**；与 `--all-stages` 互斥。品名搜索也可能返回 SKU 匹配结果，核对每条 `sku_code`。形成供货建议或需求满足方案前，必须通过 `get-supplier-alerts` 按 `supplier_id` 核对资质与逾期跟进风险，或逐一查询详情完成同等核对；过期来源标注待核验，不视为无风险采购来源。
- 名录与库存支持 `--page`（默认 1）和 `--page-size`（默认 20，范围 1–100）。`--all` 从第一页合并全部可见页，要求 `--page=1`；结果包含 `all_pages: true` 与 `pages_fetched`。分页期间数据变化可能导致读取失败，不能把失败的部分结果当作完整汇总。
- 详情目标三选一。编码与名称先检索全部匹配页再精确比较；不存在或同名歧义返回错误，不选择第一条。详情保留后端字段脱敏，时间轴截取最近 5 条，不补造缺少的 `followups`。
- `--expire-days` 范围为 0–365。预警分组为 `overdue`、`qualification_expiring`、`qualification_expired`、`tight_inventory`。
- 汇总可省略 `--dimension`；传 `type`、`stage` 或 `grade` 时，在后端 KPI 与分布外追加对应 `dimension` 和 `distribution`。仅董事长、总经理与采购总监可调用；业务员返回 403，不能自行拼出受限汇总。

## 写入命令

下列仅为格式示例；必须先有当前用户对实际目标、内容及操作的明确授权。

```text
python srm_query.py add-supplier-followup --supplier-id 1 --method 电话 --content "已核实本周参考库存，待书面确认交期" --result 持续洽谈 --next-plan "核对书面交期" --next-followup-at 2026-12-25
python srm_query.py update-supplier-stage --supplier-id 1 --stage 商务议价
```

跟进必填：`--supplier-id`、`--method`、`--content`、`--result`。可选：`--followup-date`（ISO 8601 时间）、`--next-plan`、`--next-followup-at`（ISO 日期）、`--stage-after`。未传沟通时间时由后端记录当前时间；需要时显式使用带时区时间，避免跨机器本地时区歧义。

| 参数 | 可选值 |
| --- | --- |
| `--method` | 验厂考察、样品评测、线上会议、商务来访、电话、微信、邮件 |
| `--result` | 通过、持续洽谈、需整改、待补资料、准入合格、暂停合作、淘汰 |
| `--stage` / `--stage-after` | 初次寻源、资质初审、打样评测、商务议价、合格准入、观察整改 |

跟进结果中的 `暂停合作`、`淘汰` 只是沟通结论，不会自动冻结供应商。不得借这些值声称已完成停用。写入由后端再次检查角色、归属与 AI 来源，并与审计一并提交；无权限返回错误。
