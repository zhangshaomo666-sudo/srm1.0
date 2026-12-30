# SRM v3 行业模板

首次启动时安装 `ai_solution`，之后从 SQLite 读取已安装模板。修改 YAML 后重新应用才生效。人员账号、凭据、服务地址、数据库和附件目录由现有部署流程管理。

| 模板 | 内容 | 规则 |
| --- | --- | --- |
| [AI 公司](../templates/ai_solution.yaml) | v2 的六阶段、三板块及权限 | 台账开启，资质临期 30 天，附件上限 10 MiB |
| [通用企业](../templates/general_srm.yaml) | 四类供应商、六阶段、三板块与外部档案编号 | 台账关闭，资质临期 60 天 |

## 文件格式

两套模板均以 `dicts` 按字典类型分组，以 `roles` 列出角色策略。以下为 AI 公司模板中的字典片段。

```yaml
dicts:
  department:
    - {code: 总裁办, name: 总裁办, sort_order: 10}
  qualification_status:
    - {code: valid, name: 有效, sort_order: 10}
```

旧文件仍可用平铺的 `dictionaries` 和 `role_policies`，同一份文件内每对新旧键只能选一种。字典顺序、权限列表及默认值按原规则解析。本人或他人的字段组省略或设为 `false` 时均隐藏。数据库和元数据 API 继续使用原有结构。

## 安装与预检

先备份目标 SQLite 文件，并在切换期间暂停业务写入。以下示例在数据库副本上运行。脚本在一个 SQLite 事务中检查阶段映射、迁移及外键。预检最终回滚，正常应用才提交。模板支持不超过 256 KB 的 YAML 或 JSON。

```powershell
$dbCopy = 'backend/data/srm-v3-preview.db'

# general_srm.yaml 保留 6 个阶段代码，直接切换无需 --stage-map；
# 若自定义模板删除或合并了仍有引用的阶段，需先提供 --stage-map 映射：
.\.venv\Scripts\python scripts/apply_template.py --file templates/general_srm.yaml --database $dbCopy --dry-run
.\.venv\Scripts\python scripts/apply_template.py --file templates/general_srm.yaml --database $dbCopy
```

`--stage-map` 也支持内联 JSON。只改显示名时保留代码。仍被档案或跟进引用的旧阶段必须保留或映射。已冻结记录只能映射到冻结语义阶段。阶段合并后如需精确恢复，使用原库备份。附件 ID、文件名、落盘目录及审计记录沿用原值。旧类别、等级等仍可读和筛选，新增档案使用启用项。暂未定义的旧自定义值随档案保留。

`python -m backend.seed_data` 用于 AI 公司演示资料。模板切换保留人员与工号，空白通用部署需独立初始化人员。Web 首次打开可用 `?employee=员工工号` 选择已存在的身份，后续账号菜单读取当前身份有权查看的人员目录。品牌图片使用前端同源静态资源，默认 Logo 对应随包发布的 TsingWin 字标。

## 保存结构与接口

| 表 | 用途 |
| --- | --- |
| `app_settings` | 已安装模板标识、品牌、开关、规则、自定义字段与 AI 红线 |
| `srm_pools`、`srm_stages` | 板块、阶段与默认、合格、风险、冻结语义 |
| `srm_dict_items` | 部门、类别、二级分类、等级、资质、库存与沟通字典 |
| `role_policies` | 行范围、本人及他人字段组、写范围、人员目录范围与操作权限 |
| `suppliers.extra_fields` | 档案的可选 JSON 扩展值 |

- `GET /api/meta/config` 返回 Web 使用的完整模板。 `GET /api/meta/schema` 返回业务字典、阶段与当前角色策略。两者均沿用现有身份认证。
- 同级筛选接受重复参数或逗号分隔，跨字段取交集。模板可将选择限制为单选。资质阈值影响显示、筛选、汇总和预警默认值。
- 新增与编辑支持 `extra_fields`。按键合并，`null` 清除该键。服务端校验类型和字段组权限，CSV 同步防护公式注入。
- 台账、附件、导出关闭时，对应入口和接口受限。关闭台账仍可在授权详情查看目录。关闭资质后，名录、表单和 CSV 省略资质字段。
- AI 请求将阶段设为任何 `is_frozen: true` 状态均返回 403。业务接口无物理删除。模板安全红线必须为 `true`，令牌仍由原有认证校验。

`python skill/srm_query.py get-schema` 查看当前实例配置。详见 [Skill 命令参考](../skill/references/cli.md)。
