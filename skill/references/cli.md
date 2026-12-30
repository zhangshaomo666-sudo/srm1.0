# SRM CLI 参数参考

`srm_query.py` 与 `SKILL.md` 位于同一目录。下列示例在该目录运行；其他目录使用脚本绝对路径。只需要 Python 3.11+ 和可访问的 SRM HTTP 服务。

## 配置与输出

将 [config.example.json](../config.example.json) 复制为 `srm_query.py` 同级的 `config.json`，把 `api_base_url` 填成远程运行环境可访问的 SRM 地址。`default_user_id` 为可选字符串，由部署者设置为已确认的授权身份。省略该字段或设为 `null`，且未指定参数或环境工号时，使用只读服务身份 `EMP008`。ZIP 只包含配置模板。

```powershell
Copy-Item .\config.example.json .\config.json
# 首次部署时在 config.json 中填写可访问的服务地址。
python .\srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
```

| 通用参数 | 行为 |
| --- | --- |
| `--api-base URL` | 依次使用参数、`SRM_API_BASE`、`config.json` 的 `api_base_url`、`http://127.0.0.1:8001` |
| `--user-id ID` | 依次使用参数、`SRM_USER_ID`、`config.json` 的 `default_user_id`、只读服务身份 `EMP008` |
| `--switch-token TOKEN` | SRM 短时切换令牌。优先于 `SRM_SWITCH_TOKEN`，不从配置模板读取 |
| `--timeout SECONDS` | 每次 HTTP 请求超时；默认 15 秒，须为大于 0 且不超过 120 的有限数值 |

通用参数可放在子命令前或后。请求来源固定为 `ai_skill`。默认 EMP008 无需令牌。有效工号为其他值且未提供令牌时，CLI 返回 `switch_token_required`，不发送请求；后台拒绝令牌时返回 HTTP 403。身份或令牌被拒后禁止回退或换工号重试。脚本拒绝 URL 内嵌账号、查询串、片段和重定向。

用户明确提供目标工号与 SRM 令牌时，直接把两项交给后端校验，禁止口头切换或猜测 CRM 工号映射。下例中 `$providedToken` 代表用户提供的 SRM 令牌。

```powershell
python .\srm_query.py --user-id EMP003 --switch-token $providedToken get-supplier-summary
```

成功时标准输出为 UTF-8 JSON，退出码 `0`。返回的 `authentication_method` 为 `default` 或 `switch_token`，后者含 `token_id`。回复末尾标注 `request_user_id` 与认证方式，并在令牌方式下附编号，禁止回显明文。请求失败时 stderr 输出 `error`（HTTP 失败含 `status`），未附认证方式时工号只代表尝试身份。参数错误退出码 `2`。写入失败不自动重试。

## 模板元数据

```text
python srm_query.py get-schema
python srm_query.py search-suppliers --pool admission --stage 初步接洽,评估询价 --type 产品采购
```

`get-schema` 读取 `GET /api/meta/schema`，返回当前模板标识、功能开关、板块与阶段语义、字典、自定义字段和当前身份策略。以上第二条命令适用于通用企业模板。业务命令将代码交给后端按当前模板验证。把代码与展示名称区分开，避免将默认模板的字典套用到其他部署。服务端 YAML 的分组 `dicts` 和 `roles` 由服务端解析。API 继续以 `dictionaries` 返回平铺字典，并通过 `role_policy` 返回当前身份策略。Skill 包中的 `config.example.json` 仅提供 CLI 连接配置。

## 查询命令

```text
python srm_query.py search-suppliers --keyword 原料 --type 原材料 --stage 合格准入 --grade A级核心 --all
python srm_query.py search-suppliers --pool admission --type 服务外包 --sub-category 法务外包,知识产权 --qualification-status expiring --qualification-status expired --all
python srm_query.py search-suppliers --type 硬件设备 --pool qualified --all
python srm_query.py check-inventory --sku SKU-A100 --only-qualified --all
python srm_query.py check-inventory --keyword 标准组件 --only-qualified --all
python srm_query.py get-supplier-detail --code SUP-2026-0001
python srm_query.py get-supplier-detail --name 华东恒瑞原料有限公司
python srm_query.py get-supplier-detail --supplier-id 1
python srm_query.py get-supplier-alerts --expire-days 30
python srm_query.py get-supplier-summary --dimension type --user-id EMP003 --switch-token <SRM短时令牌>
```

七名人员为 EMP002 晟总、EMP003 郭总、EMP004 岑、EMP005 庞、EMP006 张、EMP011 马、EMP010 系统管理员。另保留默认只读服务身份 EMP008。干净种子库有 150 家供应商和 450 条目录项。`SUP-2026-0001` 对应华东恒瑞原料有限公司。

- 名录和库存均接受 `--pool`。取值 `admission`（资质初审、打样评测、商务议价）、`qualified`（合格准入）、`risk`（观察整改、冻结停用）。按最近跟进或建档时间倒序。
- 同级筛选 `--type`、`--sub-category`、`--stage`、`--qualification-status`、`--item-status`、`--owner-id` 和 `--grade` 可重复或以半角逗号分隔。字段内取并集，字段间取交集。类别、二级分类、阶段、资质状态、物料状态和等级均以 `get-schema` 返回的字典 `code` 传参；接口响应同时返回原 `code` 及动态查字典生成的 `*_label` 显示名（如 `qualification_status_label`、`status_label`、`stage_label`、`supplier_type_label`、`grade_label`），面向用户展示时统一输出中文显示名，不得直接暴露英文 `code`。负责人使用本地数字 ID。
- `check-inventory` 必须且只能传 `--sku` 或 `--keyword`。默认不限制阶段；`--only-qualified` 仅返回合格准入且未暂停供货的物料，**不会过滤资质过期或临期供应商**；与 `--all-stages` 互斥。品名搜索也可能返回 SKU 匹配结果，核对每条 `sku_code`。形成供货建议或需求满足方案前，必须通过 `get-supplier-alerts` 按 `supplier_id` 核对资质与逾期跟进风险，或逐一查询详情完成同等核对；过期来源标注待核验，不视为无风险采购来源。
- 名录与库存支持 `--page`（默认 1）和 `--page-size`（默认 20，范围 1–100）。`--all` 从第一页合并全部可见页，要求 `--page=1`；结果包含 `all_pages: true` 与 `pages_fetched`。分页期间数据变化可能导致读取失败，不能把失败的部分结果当作完整汇总。
- 详情目标三选一。编码与名称先检索全部匹配页再精确比较；不存在或同名歧义返回错误，不选择第一条。详情保留后端字段脱敏，时间轴截取最近 5 条，不补造缺少的 `followups`。
- `--expire-days` 范围为 0–365。省略时使用当前模板的规则。预警分组为 `overdue`、`qualification_expiring`、`qualification_expired`、`tight_inventory`。
- 汇总可省略 `--dimension`；传 `type`、`stage` 或 `grade` 时，在后端 KPI 与分布外追加对应 `dimension` 和 `distribution`，同时在 `labels` 中返回各维度及 `qualification_status` 的 `code → 显示名` 映射，回复展示时优先使用 `labels` 中的中文显示名。两位总负责人可查全公司汇总，系统管理员可查准入后的汇总。其他身份调用此接口返回 403。
- 目录的 `timing_mode` 为 `days` 时输出 `lead_time_days`，为 `metric` 时输出 `completion_time_metric`。时效缺失以空值返回。服务档案同时返回 `sub_category`。

## 只读审计

```powershell
python .\srm_query.py audit-logs --user-id EMP003 --switch-token $providedToken --days 7 --action update --limit 10 --page 1
```

命令通过 `GET /api/audit-logs` 查询授权记录，按审计编号倒序返回一页。仅 EMP002、EMP003、EMP010 可持有效 SRM 短时令牌查询，三者均可查询全公司历史。默认 EMP008、权限不足及令牌无效均返回 403，非默认工号缺少令牌时在请求前报 403。

| 参数 | 行为 |
| --- | --- |
| `--days N` | 最近 N 个 UTC 自然日，包含当天，范围 1–3650。省略时不筛日期 |
| `--action ACTION` | 精确匹配操作类型，例如 `update`、`create_item`、`revoke_switch_token` |
| `--limit N` / `--page-size N` | 每页条数，默认 20，范围 1–100 |
| `--page N` | 页码，默认 1 |

`total` 为权限与筛选范围内的总条数。每条记录用 `changed_fields` 摘要显示字段名，隐藏 Diff 前后值。回复仅作只读展示，可标注敏感字段的值已脱敏。严禁复述明文切换令牌、PIN 或主口令。读取仍遵循后端既有的令牌使用留痕。

## 写入命令

以下写入命令须通过通用参数传入有效短时令牌和对应工号。示例 ID 使用实际查询结果替换。

```text
python srm_query.py create-supplier --name 云溪合规咨询有限公司 --type 服务外包 --sub-category 法务外包 --contact-name 陈明 --contact-info contact@example.invalid --source-channel 内部推荐
python srm_query.py create-supplier --name 云溪合规咨询有限公司 --type 服务外包 --sub-category 法务外包 --contact-name 陈明 --contact-info contact@example.invalid --source-channel 内部推荐 --confirm
python srm_query.py edit-supplier --supplier-id 151 --sub-category 合同复核
python srm_query.py add-supplier-item --supplier-id 151 --sku SKU-LEGAL-01 --name 合同复核 --completion-time-metric "收齐材料后四个工作小时内交付初稿"
python srm_query.py edit-supplier-item --supplier-id 151 --item-id 451 --completion-time-metric "按约定时间提交书面复核结论"
```

- 建档每次先查重。未加 `--confirm` 时只查询并返回 `confirmation_required`。有可见或隐藏的查重命中时停止提交，后端仍在落库前检查精确重复。建档默认资质初审，后端将负责人设为调用者。负责人、协作人、支持人员仅由总负责人在 Web 端分派。
- `create-supplier` 和 `edit-supplier` 支持 `--extra-fields '{"vendor_ref":"EXT-101"}'`。服务端校验当前模板定义与字段分组权限，更新按键合并，传 `null` 清除该键。
- 编辑主档仅接收名称、类别、二级分类、等级、常规阶段、联系人、联系方式、寻源渠道、默认交期、结算条件、年采金额、资质到期、下次跟进和备注。可用 `--clear-sub-category` 清空二级分类，切换到其他大类也会清空该字段。
- 新增供货需要 `--supplier-id`、`--sku`、`--name`。编辑需要 `--supplier-id`、`--item-id` 及至少一个字段。非服务外包可用 `--lead-time-days`；服务外包用 `--completion-time-metric` 填写自定义完成标准，最多 200 字符，使用 `--clear-completion-time-metric` 清空。
- EMP002、EMP003 可在全公司范围维护主档、目录和跟进。EMP004、EMP005、EMP006、EMP011 共享脱敏名录与库存，仅可维护本人负责记录。EMP010 在合格准入、观察整改和冻结停用范围内可看明文并追加跟进，不可通过跟进改阶段。EMP008 的业务写入返回 403。EMP001、EMP007、EMP009 已停用，无法签发令牌。不可见对象返回 404。写入与带 `switch_token_id` 的 `ai_skill` 字段级审计同一事务提交，失败后先核实结果。

```text
python srm_query.py add-supplier-followup --supplier-id 1 --method 电话 --content "已核实本周参考库存，待书面确认交期" --result 持续洽谈 --next-plan "核对书面交期" --next-followup-at 2026-12-25
python srm_query.py update-supplier-stage --supplier-id 1 --stage 商务议价
```

跟进必填：`--supplier-id`、`--method`、`--content`、`--result`。可选：`--followup-date`（ISO 8601 时间）、`--next-plan`、`--next-followup-at`（ISO 日期）、`--stage-after`。未传沟通时间时由后端记录当前时间；需要时显式使用带时区时间，避免跨机器本地时区歧义。

| 参数 | 可选值 |
| --- | --- |
| `--method` | 验厂考察、样品评测、线上会议、商务来访、电话、微信、邮件 |
| `--result` | 通过、持续洽谈、需整改、待补资料、准入合格、暂停合作、淘汰 |
| `--stage` / `--stage-after` | 资质初审、打样评测、商务议价、合格准入、观察整改 |

上表列举 AI 公司模板值。其他部署先用 `get-schema` 核对字典。任何 `is_frozen: true` 的阶段写入由后端拦截并返回 403。

跟进结果中的 `暂停合作`、`淘汰` 只是沟通结论，不会自动冻结供应商。不得借这些值声称已完成停用。写入由后端再次检查角色、归属与 AI 来源，并与审计一并提交；无权限返回错误。
