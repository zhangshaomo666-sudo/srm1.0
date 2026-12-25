# SRM CLI 参数参考

`srm_query.py` 与 `SKILL.md` 位于同一目录。下列示例在该目录运行；其他目录使用脚本绝对路径。只需要 Python 3.11+ 和可访问的 SRM HTTP 服务。

## 配置与输出

将 [config.example.json](../config.example.json) 复制为 `srm_query.py` 同级的 `config.json`，把 `api_base_url` 填成远程运行环境可访问的 SRM 地址。`default_user_id` 为可选字符串，由部署者设置为已确认的授权身份。省略该字段或设为 `null`，且未指定参数或环境工号时，使用演示业务员 `EMP008`。ZIP 只包含配置模板。

```powershell
Copy-Item .\config.example.json .\config.json
# 首次部署时在 config.json 中填写可访问的服务地址。
python .\srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
```

| 通用参数 | 行为 |
| --- | --- |
| `--api-base URL` | 依次使用参数、`SRM_API_BASE`、`config.json` 的 `api_base_url`、`http://127.0.0.1:8001` |
| `--user-id ID` | 依次使用参数、`SRM_USER_ID`、`config.json` 的 `default_user_id`、演示业务员 `EMP008` |
| `--switch-token TOKEN` | SRM 短时切换令牌。优先于 `SRM_SWITCH_TOKEN`，不从配置模板读取 |
| `--timeout SECONDS` | 每次 HTTP 请求超时；默认 15 秒，须为大于 0 且不超过 120 的有限数值 |

通用参数可放在子命令前或后。请求来源固定为 `ai_skill`。默认 EMP008 无需令牌。有效工号为其他值且未提供令牌时，CLI 返回 `switch_token_required`，不发送请求；后台拒绝令牌时返回 HTTP 403。身份或令牌被拒后禁止回退或换工号重试。脚本拒绝 URL 内嵌账号、查询串、片段和重定向。

用户明确提供目标工号与 SRM 令牌时，直接把两项交给后端校验，禁止口头切换或猜测 CRM 工号映射。下例中 `$providedToken` 代表用户提供的 SRM 令牌。

```powershell
python .\srm_query.py --user-id EMP003 --switch-token $providedToken get-supplier-summary
```

成功时标准输出为 UTF-8 JSON，退出码 `0`。返回的 `authentication_method` 为 `default` 或 `switch_token`，后者含 `token_id`。回复末尾标注 `request_user_id` 与认证方式，并在令牌方式下附编号，禁止回显明文。请求失败时 stderr 输出 `error`（HTTP 失败含 `status`），未附认证方式时工号只代表尝试身份。参数错误退出码 `2`。写入失败不自动重试。

## 查询命令

```text
python srm_query.py search-suppliers --keyword 原料 --type 原材料 --stage 合格准入 --grade A级核心 --all
python srm_query.py search-suppliers --type 服务外包 --sub-category 法务外包 --all
python srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
python srm_query.py check-inventory --keyword 标准组件 --only-qualified --all
python srm_query.py get-supplier-detail --code SUP-2026-0001
python srm_query.py get-supplier-detail --name 华东恒瑞原料有限公司
python srm_query.py get-supplier-detail --supplier-id 1
python srm_query.py get-supplier-alerts --expire-days 30
python srm_query.py get-supplier-summary --dimension type --user-id EMP003 --switch-token <SRM短时令牌>
```

方案 B 的七个启用账号为 EMP002、EMP003、EMP004、EMP005、EMP006、EMP008、EMP010。干净种子库有 150 家供应商（含 22 家服务外包）和 450 条目录项。周采购总监与林总经理均可查到 150 家种子档案。两个采购员在 AI 入口分别可见本人 50 家。`SUP-2026-0001` 对应华东恒瑞原料有限公司。

- `search-suppliers` 支持精确匹配 `--sub-category`。`--type` 可选 `原材料`、`代工生产`、`物流仓储`、`耗材辅料`、`服务外包`。`--grade` 可选 `A级核心`、`B级常规`、`C级备选`、`待评估`。
- `check-inventory` 必须且只能传 `--sku` 或 `--keyword`。默认不限制阶段；`--only-qualified` 仅返回合格准入且未暂停供货的物料，**不会过滤资质过期或临期供应商**；与 `--all-stages` 互斥。品名搜索也可能返回 SKU 匹配结果，核对每条 `sku_code`。形成供货建议或需求满足方案前，必须通过 `get-supplier-alerts` 按 `supplier_id` 核对资质与逾期跟进风险，或逐一查询详情完成同等核对；过期来源标注待核验，不视为无风险采购来源。
- 名录与库存支持 `--page`（默认 1）和 `--page-size`（默认 20，范围 1–100）。`--all` 从第一页合并全部可见页，要求 `--page=1`；结果包含 `all_pages: true` 与 `pages_fetched`。分页期间数据变化可能导致读取失败，不能把失败的部分结果当作完整汇总。
- 详情目标三选一。编码与名称先检索全部匹配页再精确比较；不存在或同名歧义返回错误，不选择第一条。详情保留后端字段脱敏，时间轴截取最近 5 条，不补造缺少的 `followups`。
- `--expire-days` 范围为 0–365。预警分组为 `overdue`、`qualification_expiring`、`qualification_expired`、`tight_inventory`。
- 汇总可省略 `--dimension`；传 `type`、`stage` 或 `grade` 时，在后端 KPI 与分布外追加对应 `dimension` 和 `distribution`。仅总经理和采购总监可调用。业务员返回 403，不能自行拼出受限汇总。
- 非服务外包目录输出 `lead_time_days`，服务外包目录输出 `completion_time_metric`。时效缺失以空值返回。服务档案同时返回 `sub_category`。

## 只读审计

```powershell
python .\srm_query.py audit-logs --user-id EMP003 --switch-token $providedToken --days 7 --action update --limit 10 --page 1
```

命令通过 `GET /api/audit-logs` 查询授权记录，按审计编号倒序返回一页。仅 EMP002、EMP003、EMP010 可持有效 SRM 短时令牌查询，EMP003 的部门范围由后端判定。默认 EMP008、权限不足及令牌无效均返回 403，非默认工号缺少令牌时在请求前报 403。

| 参数 | 行为 |
| --- | --- |
| `--days N` | 最近 N 个 UTC 自然日，包含当天，范围 1–3650。省略时不筛日期 |
| `--action ACTION` | 精确匹配操作类型，例如 `update`、`create_item`、`revoke_switch_token` |
| `--limit N` / `--page-size N` | 每页条数，默认 20，范围 1–100 |
| `--page N` | 页码，默认 1 |

`total` 为权限与筛选范围内的总条数。每条记录用 `changed_fields` 摘要显示字段名，隐藏 Diff 前后值。回复仅作只读展示，可标注敏感字段的值已脱敏。严禁复述明文切换令牌、PIN 或主口令。读取仍遵循后端既有的令牌使用留痕。

## 写入命令

以下命令使用短时令牌授权的采购员身份。每条命令都需要有效令牌与对应工号，可通过通用参数传入。EMP002 建档须用 `--owner-id` 指定采购负责人，EMP003 可保留本人负责或指定本部门采购负责人。示例 ID 使用实际查询结果替换。

```text
python srm_query.py create-supplier --name 云溪合规咨询有限公司 --type 服务外包 --sub-category 法务外包 --contact-name 陈明 --contact-info contact@example.invalid --source-channel 内部推荐
python srm_query.py create-supplier --name 云溪合规咨询有限公司 --type 服务外包 --sub-category 法务外包 --contact-name 陈明 --contact-info contact@example.invalid --source-channel 内部推荐 --confirm
python srm_query.py edit-supplier --supplier-id 151 --sub-category 合同复核
python srm_query.py add-supplier-item --supplier-id 151 --sku SKU-LEGAL-01 --name 合同复核 --completion-time-metric "收齐材料后四个工作小时内交付初稿"
python srm_query.py edit-supplier-item --supplier-id 151 --item-id 451 --completion-time-metric "按约定时间提交书面复核结论"
```

- 建档每次先查重。未加 `--confirm` 时只查询并返回 `confirmation_required`。有可见或隐藏的查重命中时停止提交，后端仍在落库前检查精确重复。采购员建档时由后端设置本人为负责人，管理者可用 `--owner-id` 指定权限内采购人员。
- 编辑主档仅接收名称、类别、二级分类、等级、常规阶段、联系人、联系方式、寻源渠道、默认交期、结算条件、年采金额、资质到期、下次跟进和备注。可用 `--clear-sub-category` 清空二级分类，切换到其他大类也会清空该字段。
- 新增供货需要 `--supplier-id`、`--sku`、`--name`。编辑需要 `--supplier-id`、`--item-id` 及至少一个字段。非服务外包可用 `--lead-time-days`；服务外包用 `--completion-time-metric` 填写自定义完成标准，最多 200 字符，使用 `--clear-completion-time-metric` 清空。
- EMP002 可在全公司范围写入，EMP003 限采购部，EMP004、EMP005 限本人负责。EMP006、EMP008、EMP010 的主档和目录写入返回 403。EMP001、EMP007、EMP009 已停用，无法签发令牌。不可见对象返回 404。写入与带 `switch_token_id` 的 `ai_skill` 字段级审计同一事务提交，失败后先核实结果。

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
