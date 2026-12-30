<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { accountLabel, canAudit } from '../lib/domain.js'
import { dictName, stageName } from '../lib/product.js'

const props = defineProps({
  api: { type: Object, required: true },
  user: { type: Object, default: null },
  users: { type: Array, default: () => [] },
  refreshToken: { type: Number, default: 0 },
})

const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const operatorId = ref('')
const loading = ref(false)
const error = ref('')
const expanded = ref(new Set())
const allowed = computed(() => canAudit(props.user))
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const pageStart = computed(() => total.value ? (page.value - 1) * pageSize.value + 1 : 0)
const pageEnd = computed(() => Math.min(page.value * pageSize.value, total.value))
let requestVersion = 0
let disposed = false

const actionNames = {
  create: '新建档案', update: '编辑档案', change_stage: '阶段变更', assign: '转派负责',
  add_followup: '新增跟进', followup_sync: '跟进同步', create_item: '新增物料', update_item: '库存维护',
  upload_attachment: '上传附件',
  toggle_sub_category: '二级分类启停', migrate_sub_category: '二级分类迁移',
  issue_switch_token: '签发令牌', revoke_switch_token: '吊销令牌', use_switch_token: '令牌访问',
}
const targetNames = { supplier: '供应商', supplier_item: '供货物料', followup: '考察跟进', demo_switch_token: '短时令牌' }
const fieldNames = {
  id: '记录编号', supplier_id: '供应商编号', supplier_code: '业务编码', supplier_name: '供应商名称',
  supplier_type: '供应类别', grade: '供应等级', stage: '合作阶段', contact_name: '联系人', contact_info: '联系方式',
  owner_id: '负责人', collaborator_ids: '协作人员', department_id: '归属部门', source_channel: '寻源渠道',
  lead_time_days: '交期天数', payment_terms: '结算账期', estimated_annual_amount: '预估年采额',
  qualification_expire_at: '资质到期日', need_support: '需要支持', support_detail: '支持说明',
  support_assignee_id: '支持人员', last_followup_at: '最近跟进', next_followup_at: '下次跟进',
  remark: '敏感备注', created_at: '创建时间', updated_at: '更新时间', sku_code: '物料编码',
  item_name: '物料名称', spec: '规格型号', available_stock: '参考库存', moq: '起订量',
  unit_cost: '参考底价', status: '供货状态', operator_id: '操作人员', followup_date: '沟通时间',
  followup_method: '沟通方式', content: '沟通内容', result: '沟通结果', next_plan: '下一步计划', stage_after: '跟进阶段', seed_key: '样本标识',
  sub_category: '二级分类', parent_code: '所属大类', enabled: '启用状态',
  affected_count: '影响条数', affected_supplier_ids: '影响供应商编号',
  completion_time_metric: '完成时间指标', attachment_id: '附件编号',
  original_filename: '文件名', size_bytes: '大小（字节）', content_type: '文件类型', category: '附件分类', uploaded_by: '上传人员',
}

function personName(id) {
  const person = props.users.find((entry) => entry.id === id)
  return person ? accountLabel(person) : `员工 ${id}`
}

function formatTime(value) {
  if (!value) return '—'
  const parsed = new Date(/[zZ]$|[+-]\d{2}:\d{2}$/.test(value) ? value : `${value}Z`)
  if (Number.isNaN(parsed.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(parsed)
}

function changes(row) {
  if (!row.changes_json || typeof row.changes_json !== 'object' || Array.isArray(row.changes_json)) return []
  return Object.entries(row.changes_json).map(([field, diff]) => ({
    field, label: fieldNames[field] || field,
    before: diff?.before, after: diff?.after,
  }))
}

function formatValue(value, field) {
  if (value === null || value === undefined || value === '') return '—'
  if (field === 'stage' || field === 'stage_after') return stageName(value)
  const dictionary = { supplier_type: 'category', parent_code: 'category', sub_category: 'sub_category', status: 'item_status', grade: 'grade',
    department_id: 'department', source_channel: 'source_channel', followup_method: 'followup_method', result: 'followup_result' }[field]
  if (dictionary) return dictName(dictionary, value)
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (['owner_id', 'operator_id', 'support_assignee_id', 'uploaded_by'].includes(field)) return personName(value)
  if (field === 'collaborator_ids' && Array.isArray(value)) return value.map(personName).join('、') || '—'
  if (field === 'affected_supplier_ids' && Array.isArray(value)) return value.map(id => `#${id}`).join('、') || '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function toggle(id) {
  const next = new Set(expanded.value)
  next.has(id) ? next.delete(id) : next.add(id)
  expanded.value = next
}

async function fetchLogs() {
  const version = ++requestVersion
  rows.value = []
  expanded.value = new Set()
  error.value = ''
  if (!allowed.value || !props.api) {
    total.value = 0
    loading.value = false
    return
  }
  loading.value = true
  try {
    const response = await props.api.get('/audit-logs', {
      page: page.value, page_size: pageSize.value, user_id: operatorId.value || undefined,
    })
    if (disposed || version !== requestVersion) return
    total.value = response.total
    if (page.value > pageCount.value) {
      page.value = pageCount.value
      return fetchLogs()
    }
    rows.value = response.items
  } catch (cause) {
    if (disposed || version !== requestVersion) return
    total.value = 0
    error.value = cause?.message || '审计日志加载失败，请重试'
  } finally {
    if (!disposed && version === requestVersion) loading.value = false
  }
}

function movePage(value) {
  if (loading.value || value < 1 || value > pageCount.value) return
  page.value = value
  fetchLogs()
}

function resetPage() {
  page.value = 1
  fetchLogs()
}

watch(() => [props.user?.id, props.user?.role, props.api, props.refreshToken], () => {
  page.value = 1
  total.value = 0
  fetchLogs()
}, { immediate: true })

onBeforeUnmount(() => { disposed = true; requestVersion += 1 })
</script>

<template>
  <section class="panel audit-panel" aria-labelledby="audit-heading" :aria-busy="loading">
    <header class="panel-header audit-heading">
      <div><h2 id="audit-heading" class="panel-title">审计日志</h2></div>
      <div v-if="allowed" class="audit-tools">
        <select v-model="operatorId" aria-label="审计操作人" @change="resetPage">
          <option value="">全部操作人</option>
          <option v-for="person in users" :key="person.id" :value="person.id">{{ accountLabel(person) }}</option>
        </select>
        <button type="button" class="btn btn-ghost" :disabled="loading" @click="fetchLogs">刷新</button>
      </div>
    </header>
    <div v-if="!allowed" class="empty-state">无审计访问权限</div>
    <div v-else-if="error" class="error-banner audit-error" role="alert"><span>{{ error }}</span><button type="button" class="btn btn-ghost" @click="fetchLogs">重试</button></div>
    <div v-else-if="loading" class="empty-state audit-loading" role="status">正在加载审计记录…</div>
    <div v-else-if="!rows.length" class="empty-state audit-empty"><span class="audit-empty-mark" aria-hidden="true">≡</span><strong>暂无审计记录</strong></div>
    <template v-else>
      <div class="table-wrap">
        <table class="data-table audit-table">
          <thead><tr><th>时间</th><th>操作人</th><th>来源</th><th>操作</th><th>对象</th><th>字段变更</th><th class="audit-control">详情</th></tr></thead>
          <tbody>
            <template v-for="row in rows" :key="row.id">
              <tr :class="{ 'audit-expanded': expanded.has(row.id) }">
                <td class="audit-time">{{ formatTime(row.created_at) }}</td>
                <td>{{ row.user_id == null ? '本地令牌管理' : personName(row.user_id) }}</td>
                <td><span class="badge" :class="row.client_source === 'ai_skill' ? 'audit-ai' : 'badge-muted'">{{ row.client_source === 'ai_skill' ? 'AI 助理' : '网页端' }}</span><span v-if="row.switch_token_id && row.target_type !== 'demo_switch_token'" class="audit-target-id" :title="`短时令牌 #${row.switch_token_id}`">#{{ row.switch_token_id }}</span></td>
                <td>{{ actionNames[row.action] || row.action }}</td>
                <td><span>{{ row.action === 'toggle_sub_category' ? '二级分类' : (targetNames[row.target_type] || row.target_type) }}</span><span v-if="row.target_id" class="audit-target-id">#{{ row.target_id }}</span></td>
                <td class="audit-summary"><span :title="changes(row).map(change => change.label).join('、')">{{ changes(row).slice(0, 3).map(change => change.label).join('、') }}{{ changes(row).length > 3 ? ` 等 ${changes(row).length} 项` : '' }}</span></td>
                <td class="audit-control"><button type="button" class="audit-expand-button" :aria-expanded="expanded.has(row.id)" :aria-controls="`audit-diff-${row.id}`" @click="toggle(row.id)">{{ expanded.has(row.id) ? '收起' : '展开' }}<span aria-hidden="true">{{ expanded.has(row.id) ? '−' : '+' }}</span></button></td>
              </tr>
              <tr v-if="expanded.has(row.id)" class="audit-diff-row">
                <td colspan="7"><div :id="`audit-diff-${row.id}`" class="audit-diff">
                  <div class="audit-diff-header"><span>字段</span><span>变更前</span><span>变更后</span></div>
                  <div v-for="change in changes(row)" :key="change.field" class="audit-diff-field">
                    <strong>{{ change.label }}</strong><span class="audit-before">{{ formatValue(change.before, change.field) }}</span><span class="audit-after">{{ formatValue(change.after, change.field) }}</span>
                  </div>
                  <p v-if="!changes(row).length" class="audit-caption">无字段变更明细</p>
                </div></td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
      <footer class="pagination audit-pagination">
        <span class="audit-range">共 {{ total }} 条 · 当前 {{ pageStart }}–{{ pageEnd }} 条</span>
        <div class="audit-page-controls">
          <label class="audit-page-size"><span>每页</span><select v-model.number="pageSize" aria-label="审计每页条数" @change="resetPage"><option :value="10">10 条</option><option :value="20">20 条</option><option :value="50">50 条</option></select></label>
          <button type="button" class="btn btn-ghost" :disabled="page <= 1 || loading" @click="movePage(page - 1)">上一页</button>
          <span class="audit-page-number" aria-live="polite">{{ page }} / {{ pageCount }}</span>
          <button type="button" class="btn btn-ghost" :disabled="page >= pageCount || loading" @click="movePage(page + 1)">下一页</button>
        </div>
      </footer>
    </template>
  </section>
</template>

<style scoped>
.audit-panel { overflow: hidden; border-radius: 8px; }
.audit-heading { align-items: center; flex-wrap: wrap; padding: 10px 14px; min-height: 42px; }
.audit-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.audit-tools select { font-size: 13px; max-width: 100%; }
.audit-caption { margin: 0; color: var(--text-secondary); font-size: 12px; line-height: 1.4; }
.audit-error { margin: 4px 14px 14px; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.audit-loading, .audit-empty { min-height: 220px; }
.audit-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; font-size: 12px; }
.audit-empty strong { font-size: 13px; color: var(--text); font-weight: 500; }
.audit-empty-mark { color: var(--primary); font-size: 24px; margin-bottom: 2px; }
.audit-table { min-width: 900px; }
.audit-table th { height: 40px; padding-top: 8px; padding-bottom: 8px; }
.audit-table td { height: 42px; padding-top: 8px; padding-bottom: 8px; vertical-align: middle; }
.audit-time { color: var(--text-secondary); white-space: nowrap; font-variant-numeric: tabular-nums; font-size: 12px; }
.audit-target-id { margin-left: 7px; color: var(--text-muted); font-variant-numeric: tabular-nums; font-size: 12px; }
.audit-summary { max-width: 260px; }
.audit-summary > span { display: block; max-width: 260px; overflow-wrap: anywhere; font-size: 12px; color: var(--text-secondary); }
.audit-ai { background: var(--surface-secondary); color: var(--text-secondary); border-color: var(--border); }
.audit-control { width: 86px; text-align: right; }
.audit-expand-button { display: inline-flex; align-items: center; gap: 6px; border: 0; background: transparent; color: var(--primary); font: inherit; font-size: 12px; cursor: pointer; padding: 4px 2px; white-space: nowrap; }
.audit-expand-button:focus-visible { outline: 2px solid var(--primary); outline-offset: 3px; border-radius: 6px; }
.audit-expand-button > span { font-size: 15px; }
.audit-expanded { background: var(--row-hover); }
.audit-diff-row > td { padding: 0 14px 10px; background: var(--row-hover); }
.audit-diff { border: 1px solid var(--border); border-radius: 6px; background: var(--surface); padding: 0 12px; }
.audit-diff-header, .audit-diff-field { display: grid; grid-template-columns: 150px minmax(0, 1fr) minmax(0, 1fr); gap: 16px; padding: 8px 0; font-size: 12px; line-height: 1.5; }
.audit-diff-header { color: var(--text-secondary); border-bottom: 1px solid var(--border); }
.audit-diff-field + .audit-diff-field { border-top: 1px solid var(--border); }
.audit-diff-field strong { color: var(--text); font-weight: 500; }
.audit-diff-field > span { white-space: pre-wrap; overflow-wrap: anywhere; }
.audit-before { color: var(--text-secondary); }
.audit-after { color: var(--primary); }
.audit-pagination { gap: 16px; }
.audit-range { color: var(--text-secondary); font-size: 12px; font-variant-numeric: tabular-nums; }
.audit-page-controls { display: flex; align-items: center; gap: 9px; }
.audit-page-size { display: flex; align-items: center; gap: 8px; color: var(--text-secondary); font-size: 12px; }
.audit-page-size select { border: 1px solid var(--control-border); border-radius: 6px; padding: 4px 7px; color: var(--text); background: var(--surface); font: inherit; font-size: 12px; }
.audit-page-number { min-width: 43px; text-align: center; font-size: 12px; font-variant-numeric: tabular-nums; color: var(--text); }
@media (max-width: 700px) { .audit-pagination { align-items: flex-start; flex-direction: column; } .audit-page-size > span { display: none; } .audit-diff-header, .audit-diff-field { grid-template-columns: 120px minmax(0, 1fr) minmax(0, 1fr); } }
</style>
