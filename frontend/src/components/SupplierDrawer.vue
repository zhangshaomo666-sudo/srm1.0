<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import OverlayPanel from './OverlayPanel.vue'
import SupplierAttachments from './SupplierAttachments.vue'
import { PARTIAL_UPLOAD_MESSAGE } from '../lib/attachments.js'
import { catalogLabels } from '../lib/catalogLabels.js'
import { canOwn, canCollaborate, canEdit, canEditItems, canFollowup, canFreeze, canAssign, canReadAttachments, canUploadAttachments,
  formatDate, formatMoney, personName, badgeClass, accountLabel } from '../lib/domain.js'
import { branding, customFields, customText, defaultItem, dictItem, dictName, options, stageInfo, stageName, stages, statusSemantic } from '../lib/product.js'

const props = defineProps({ supplierId: Number, user: Object, users: { type: Array, default: () => [] }, api: Object, refreshToken: Number, attachmentFailed: Boolean })
const emit = defineEmits(['close', 'edit', 'changed', 'attachments-uploaded'])
const supplier = ref(null), loading = ref(true), error = ref(''), success = ref(''), busy = ref(false)
const tab = ref(props.attachmentFailed ? 'attachments' : 'history'), showFollowup = ref(false), showAssignment = ref(false), freezeConfirm = ref(false)
const stage = ref(''), itemEditor = ref(null)
const assignment = reactive({ owner_id: '', collaborator_ids: [] })
const newFollowup = () => ({
  followup_method: defaultItem('followup_method') ?? options('followup_method')[0]?.value,
  result: defaultItem('followup_result') ?? options('followup_result')[0]?.value,
  content: '', next_plan: '', next_followup_at: '', followup_date: '', stage_after: '',
})
const followup = reactive(newFollowup())
const item = reactive({ sku_code: '', item_name: '', spec: '', available_stock: 0, moq: 1, lead_time_days: '', completion_time_metric: '', unit_cost: '', status: '正常供货' })
let itemBaseline = {}, alive = true, requestVersion = 0
onBeforeUnmount(() => { alive = false; requestVersion++ })

const editable = computed(() => supplier.value && canEdit(props.user, supplier.value))
const itemsEditable = computed(() => canEditItems(props.user, supplier.value))
const attachmentsAllowed = computed(() => canReadAttachments(props.user, supplier.value))
const attachmentsEditable = computed(() => canUploadAttachments(props.user, supplier.value))
const freezeStage = ref('')
const frozenStages = computed(() => stages.value.filter(stage => stage.is_frozen))
const labels = computed(() => catalogLabels(supplier.value?.supplier_type))
const tabs = computed(() => [
  { key: 'history', label: '考察记录', count: supplier.value?.followups?.length ?? 0 },
  { key: 'inventory', label: labels.value.tab, count: supplier.value?.items?.length ?? 0 },
  ...(attachmentsAllowed.value ? [{ key: 'attachments', label: '附件' }] : []),
])
const followupAllowed = computed(() => supplier.value && canFollowup(props.user, supplier.value))
const assignable = computed(() => supplier.value && canAssign(props.user, supplier.value))
const freezable = computed(() => supplier.value && canFreeze(props.user, supplier.value))
const regularStages = computed(() => stages.value.filter(stage => !stage.is_frozen))
const hasCosts = computed(() => supplier.value?.items?.some(row => Object.hasOwn(row, 'unit_cost')) || false)
const ownerOptions = computed(() => props.users.filter(canOwn))
const collaborators = computed(() => ownerOptions.value.filter(person => canCollaborate(person) && person.id !== Number(assignment.owner_id)))
const shownCustomFields = computed(() => customFields.value.filter(field =>
  Object.hasOwn(supplier.value?.extra_fields ?? {}, field.code)))

async function load() {
  const version = ++requestVersion
  loading.value = true; error.value = ''
  try {
    const data = await props.api.get(`/suppliers/${props.supplierId}`)
    if (!alive || version !== requestVersion) return
    supplier.value = data; stage.value = data.stage
  } catch (failure) {
    if (alive && version === requestVersion && failure.name !== 'AbortError') {
      if ([401, 403, 404].includes(failure.status)) supplier.value = null
      error.value = failure.message || '读取失败，请重试'
    }
  }
  finally { if (alive && version === requestVersion) loading.value = false }
}
watch(() => [props.supplierId, props.refreshToken], (value, previous) => {
  if (!previous || value[0] !== previous[0]) {
    supplier.value = null
    showFollowup.value = false; showAssignment.value = false; freezeConfirm.value = false
    itemEditor.value = null; success.value = ''; error.value = ''
  }
  load()
}, { immediate: true })
watch(() => assignment.owner_id, () => { assignment.collaborator_ids = assignment.collaborator_ids.filter(id => id !== Number(assignment.owner_id)) })

async function mutate(operation, message, after) {
  if (busy.value) return
  error.value = ''; success.value = ''; busy.value = true
  try {
    const originalStage = supplier.value?.stage
    const result = await operation()
    if (!alive) return
    after?.(); success.value = message
    await load()
    const changedStage = result?.stage || result?.stage_after || supplier.value?.stage
    if (alive) emit('changed', changedStage !== originalStage ? changedStage : null)
  } catch (failure) { if (alive && failure.name !== 'AbortError') error.value = failure.message || '保存失败，请重试' }
  finally { if (alive) busy.value = false }
}
function changeStage() {
  if (!editable.value || stage.value === supplier.value.stage || stageInfo(stage.value)?.is_frozen) return
  mutate(() => props.api.post(`/suppliers/${props.supplierId}/stage`, { stage: stage.value }), '合作阶段已更新')
}
function toggleFreeze() {
  freezeStage.value = frozenStages.value[0]?.code
  freezeConfirm.value = !freezeConfirm.value
}
function freeze() {
  if (!freezable.value || !stageInfo(freezeStage.value)?.is_frozen) return
  mutate(() => props.api.post(`/suppliers/${props.supplierId}/stage`, { stage: freezeStage.value }), '合作阶段已更新', () => { freezeConfirm.value = false })
}
function openAssignment() {
  assignment.owner_id = supplier.value.owner_id
  assignment.collaborator_ids = [...(supplier.value.collaborator_ids || [])]
  showAssignment.value = !showAssignment.value
}
function saveAssignment() {
  if (!assignable.value) return
  const ownerId = Number(assignment.owner_id)
  if (!ownerOptions.value.some(person => person.id === ownerId)) { error.value = '请选择有效采购负责人'; return }
  mutate(() => props.api.post(`/suppliers/${props.supplierId}/assignment`, { owner_id: ownerId, collaborator_ids: [...assignment.collaborator_ids] }), '负责人已更新', () => { showAssignment.value = false })
}
function saveFollowup() {
  if (!followupAllowed.value) return
  if (!followup.content.trim()) { error.value = '请填写沟通内容'; return }
  const payload = { followup_method: followup.followup_method, content: followup.content.trim(), result: followup.result }
  if (followup.next_plan.trim()) payload.next_plan = followup.next_plan.trim()
  if (followup.next_followup_at) payload.next_followup_at = followup.next_followup_at
  if (followup.followup_date) {
    const selected = new Date(followup.followup_date)
    if (Number.isNaN(selected.getTime())) { error.value = '请填写有效沟通时间'; return }
    payload.followup_date = selected.toISOString()
  }
  if (editable.value && followup.stage_after) payload.stage_after = followup.stage_after
  mutate(() => props.api.post(`/suppliers/${props.supplierId}/followups`, payload), '考察记录已追加', () => {
    Object.assign(followup, newFollowup())
    showFollowup.value = false
  })
}
function itemPayload() {
  return {
    sku_code: item.sku_code.trim(), item_name: item.item_name.trim(), spec: item.spec.trim() || null,
    available_stock: Number(item.available_stock), moq: Number(item.moq),
    ...(labels.value.textTiming
      ? { completion_time_metric: item.completion_time_metric.trim() || null }
      : { lead_time_days: item.lead_time_days === '' ? null : Number(item.lead_time_days) }),
    unit_cost: item.unit_cost === '' ? null : String(item.unit_cost), status: item.status,
  }
}
function openItem(row = null) {
  if (!itemsEditable.value) return
  itemEditor.value = row ? row.id : 'new'
  Object.assign(item, { sku_code: row?.sku_code || '', item_name: row?.item_name || '', spec: row?.spec || '',
    available_stock: row?.available_stock ?? 0, moq: row?.moq ?? 1,
    lead_time_days: row?.lead_time_days ?? '', completion_time_metric: row?.completion_time_metric ?? '',
    unit_cost: row?.unit_cost ?? '', status: row?.status || defaultItem('item_status') })
  itemBaseline = itemPayload()
}

function moveTab(index, offset) {
  const next = tabs.value[(index + offset + tabs.value.length) % tabs.value.length].key
  tab.value = next
  document.getElementById(`${next}-tab`)?.focus()
}
function saveItem() {
  if (!itemsEditable.value) return
  const data = itemPayload()
  if (!/^SKU-[A-Z0-9][A-Z0-9-]*$/.test(data.sku_code) || data.sku_code.length > 60) { error.value = 'SKU 编码格式不正确'; return }
  if (!data.item_name) { error.value = `请填写${labels.value.name}`; return }
  if (!Number.isSafeInteger(data.available_stock) || data.available_stock < 0 || !Number.isSafeInteger(data.moq) || data.moq < 1) { error.value = '库存应为非负整数，MOQ 应为正整数'; return }
  if (data.lead_time_days != null && (!Number.isInteger(data.lead_time_days) || data.lead_time_days < 1 || data.lead_time_days > 36500)) { error.value = `${labels.value.timing}应为 1–36500 的整数`; return }
  if (data.unit_cost !== null && !/^\d{1,14}(\.\d{1,2})?$/.test(data.unit_cost)) { error.value = '底价应为非负数，最多两位小数'; return }
  const isNew = itemEditor.value === 'new'
  const payload = isNew ? data : Object.fromEntries(Object.entries(data).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(itemBaseline[key])))
  if (!isNew && !Object.keys(payload).length) { itemEditor.value = null; return }
  const url = `/suppliers/${props.supplierId}/items`
  mutate(() => isNew ? props.api.post(url, payload) : props.api.patch(`${url}/${itemEditor.value}`, payload),
    `${labels.value.entity}${isNew ? '已新增' : '已更新'}`, () => { itemEditor.value = null })
}
</script>

<template>
  <OverlayPanel :title="`${branding.entity_label}详情`" kind="drawer" :close-disabled="busy" @close="emit('close')">
    <div class="drawer-body">
      <div v-if="loading && !supplier" class="empty-state" role="status">正在读取档案…</div>
      <div v-if="error" class="notice notice-error" role="alert">{{ error }} <button v-if="!supplier" type="button" class="btn btn-ghost" @click="load">重试</button></div>
      <div v-if="success" class="notice notice-success" role="status">{{ success }}</div>
      <template v-if="supplier">
        <section class="supplier-hero">
          <div class="supplier-hero-text"><p class="eyebrow">{{ supplier.supplier_code }}</p><h2>{{ supplier.supplier_name }}</h2><div class="badge-row"><span class="badge" :class="badgeClass(supplier.stage)">{{ stageName(supplier.stage) }}</span><span class="badge badge-neutral">{{ dictName('grade', supplier.grade) }}</span><span v-if="supplier.qualification_status" class="badge" :class="supplier.qualification_status === 'expired' ? 'badge-danger' : supplier.qualification_status === 'expiring' ? 'badge-warning' : 'badge-neutral'">{{ dictName('qualification_status', supplier.qualification_status) }}</span><span v-if="supplier.need_support" class="badge badge-info">需支持</span><span v-if="supplier.sub_category" class="badge badge-neutral supplier-sub-category">{{ dictName('sub_category', supplier.sub_category) }}</span></div></div>
          <button v-if="editable" type="button" class="btn btn-primary" :disabled="busy" @click="emit('edit', supplier)">编辑档案</button>
        </section>
        <dl class="detail-grid">
          <div><dt>供应类别</dt><dd>{{ dictName('category', supplier.supplier_type) }}</dd></div>
          <div v-if="supplier.owner_id"><dt>采购负责</dt><dd>{{ personName(users, supplier.owner_id) }}</dd></div>
          <div v-if="!labels.textTiming"><dt>默认{{ labels.timing }}</dt><dd>{{ supplier.lead_time_days ?? '—' }}<span v-if="supplier.lead_time_days != null"> 天</span></dd></div>
          <div><dt>{{ labels.tab }}</dt><dd>{{ supplier.items?.length || 0 }} 项{{ labels.entity }}</dd></div>
          <div v-if="supplier.qualification_status"><dt>资质到期</dt><dd>{{ formatDate(supplier.qualification_expire_at) }}</dd></div>
          <div v-if="Object.hasOwn(supplier, 'next_followup_at')"><dt>下次跟进</dt><dd :class="{ 'text-danger': supplier.followup_overdue }">{{ formatDate(supplier.next_followup_at) }}<span v-if="supplier.followup_overdue"> · 已逾期</span></dd></div>
          <div v-if="Object.hasOwn(supplier, 'contact_name')"><dt>联系人员</dt><dd>{{ supplier.contact_name || '—' }}</dd></div>
          <div v-if="Object.hasOwn(supplier, 'contact_info')"><dt>联系方式</dt><dd>{{ supplier.contact_info || '—' }}</dd></div>
          <div v-if="Object.hasOwn(supplier, 'payment_terms')"><dt>结算条款</dt><dd>{{ supplier.payment_terms || '—' }}</dd></div>
          <div v-if="Object.hasOwn(supplier, 'estimated_annual_amount')"><dt>年采金额</dt><dd>{{ formatMoney(supplier.estimated_annual_amount) }} {{ branding.currency_symbol }}</dd></div>
          <div v-if="supplier.support_detail" class="span-2"><dt>支持事项</dt><dd>{{ supplier.support_detail }}<span v-if="supplier.support_assignee_id"> · {{ personName(users, supplier.support_assignee_id) }}</span></dd></div>
          <div v-if="supplier.remark" class="span-2"><dt>内部备注</dt><dd>{{ supplier.remark }}</dd></div>
          <div v-for="field in shownCustomFields" :key="field.code"><dt>{{ field.name }}</dt><dd>{{ customText(supplier.extra_fields[field.code]) }}</dd></div>
        </dl>
        <div v-if="editable || assignable || freezable" class="management-row">
          <form v-if="editable" class="inline-stage" @submit.prevent="changeStage"><label for="drawer-stage">合作阶段</label><select id="drawer-stage" v-model="stage" :disabled="busy"><option v-if="stageInfo(stage)?.is_frozen" :value="stage" disabled>{{ stageName(stage) }}</option><option v-for="value in regularStages" :key="value.code" :value="value.code">{{ value.name }}</option></select><button class="btn btn-ghost" :disabled="busy || stage === supplier.stage">更新阶段</button></form>
          <button v-if="assignable" type="button" class="btn btn-ghost" :disabled="busy" @click="openAssignment">转派负责</button>
          <button v-if="freezable && !stageInfo(supplier.stage)?.is_frozen && frozenStages.length" type="button" class="btn btn-danger-ghost" :disabled="busy" @click="toggleFreeze">{{ frozenStages.length === 1 ? frozenStages[0].name : '冻结停用' }}</button>
        </div>
        <div v-if="freezeConfirm" class="notice notice-warning freeze-confirm"><span>确认变更为{{ stageName(freezeStage) }}？</span><select v-if="frozenStages.length > 1" v-model="freezeStage" aria-label="冻结阶段">
            <option v-for="option in frozenStages" :key="option.code" :value="option.code">{{ option.name }}</option>
          </select><button type="button" class="btn btn-danger" :disabled="busy" @click="freeze">确认冻结</button><button type="button" class="btn btn-ghost" :disabled="busy" @click="freezeConfirm = false">取消</button></div>
        <form v-if="showAssignment && assignable" class="inline-form" @submit.prevent="saveAssignment"><h3>负责人转派</h3><fieldset :disabled="busy"><div class="form-grid"><label class="field">采购负责<select v-model="assignment.owner_id" required><option v-for="person in ownerOptions" :key="person.id" :value="person.id">{{ accountLabel(person) }}</option></select></label><div class="field span-2"><span>协作采购</span><div class="choice-list"><label v-for="person in collaborators" :key="person.id" class="checkbox-label"><input v-model="assignment.collaborator_ids" type="checkbox" :value="person.id">{{ accountLabel(person) }}</label></div></div></div><div class="inline-actions"><button type="button" class="btn btn-ghost" @click="showAssignment = false">取消</button><button class="btn btn-primary">保存转派</button></div></fieldset></form>

        <div class="drawer-tabs" role="tablist" aria-label="供应商资料">
          <button v-for="(entry, index) in tabs" :id="entry.key + '-tab'" :key="entry.key" type="button" role="tab"
            :aria-selected="tab === entry.key" :aria-controls="entry.key + '-panel'" :tabindex="tab === entry.key ? 0 : -1"
            :class="{ active: tab === entry.key }" @click="tab = entry.key" @keydown.right.prevent="moveTab(index, 1)" @keydown.left.prevent="moveTab(index, -1)">
            <span>{{ entry.label }}</span><span v-if="entry.count != null" class="tab-count">{{ entry.count }}</span>
          </button>
        </div>
        <section v-if="tab === 'history'" id="history-panel" role="tabpanel" aria-labelledby="history-tab" class="tab-panel">
          <div class="panel-heading"><h3>沟通与考察</h3><button v-if="followupAllowed" class="btn btn-primary" type="button" :disabled="busy" @click="showFollowup = !showFollowup">新增跟进</button></div>
          <form v-if="showFollowup && followupAllowed" class="inline-form followup-form" @submit.prevent="saveFollowup"><fieldset :disabled="busy"><div class="form-grid"><label class="field">沟通方式<select v-model="followup.followup_method"><option v-for="method in options('followup_method')" :key="method.value" :value="method.value">{{ method.label }}</option></select></label><label class="field">跟进结论<select v-model="followup.result"><option v-for="result in options('followup_result')" :key="result.value" :value="result.value">{{ result.label }}</option></select></label><label class="field span-2">沟通内容 <span class="required">*</span><textarea v-model="followup.content" required maxlength="20000" rows="3" placeholder="记录考察结论、沟通要点或批示"></textarea></label><label class="field">沟通时间<input v-model="followup.followup_date" type="datetime-local"></label><label class="field">下次跟进<input v-model="followup.next_followup_at" type="date"></label><label class="field span-2">下步计划<input v-model="followup.next_plan" maxlength="500" placeholder="填写下一步安排"></label><label v-if="editable" class="field span-2">推进阶段<select v-model="followup.stage_after"><option value="">保持当前阶段</option><option v-for="value in regularStages" :key="value.code" :value="value.code">{{ value.name }}</option></select></label></div><div class="inline-actions"><button type="button" class="btn btn-ghost" @click="showFollowup = false">取消</button><button class="btn btn-primary">保存跟进</button></div></fieldset></form>
          <div v-if="!Object.hasOwn(supplier, 'followups')" class="empty-state">暂无考察记录</div>
          <div v-else-if="!supplier.followups.length" class="empty-state">暂无考察记录</div>
          <ol v-else class="timeline"><li v-for="record in supplier.followups" :key="record.id" class="timeline-item"><div class="timeline-dot"></div><div class="timeline-card"><div class="timeline-meta"><strong>{{ dictName('followup_method', record.followup_method) }}</strong><span class="badge badge-neutral">{{ dictName('followup_result', record.result) }}</span><time>{{ formatDate(record.followup_date, true) }}</time></div><p v-if="Object.hasOwn(record, 'content')" class="timeline-content">{{ record.content }}</p><p v-else class="muted">内容未提供</p><p v-if="record.next_plan" class="timeline-next"><span>下步计划</span>{{ record.next_plan }}</p><div class="timeline-footer"><span>{{ personName(users, record.operator_id) }}</span><span v-if="record.next_followup_at">下次跟进 {{ formatDate(record.next_followup_at) }}</span><span v-if="record.stage_after">{{ stageName(record.stage_after) }}</span></div></div></li></ol>
        </section>
        <section v-else-if="tab === 'inventory'" id="inventory-panel" role="tabpanel" aria-labelledby="inventory-tab" class="tab-panel">
          <div class="panel-heading">
            <h3>{{ labels.tab }}</h3>
            <button v-if="itemsEditable" type="button" class="btn btn-primary" :disabled="busy" @click="openItem()">新增{{ labels.entity }}</button>
          </div>
          <form v-if="itemEditor !== null && itemsEditable" class="inline-form" @submit.prevent="saveItem">
            <h3>{{ itemEditor === 'new' ? '新增' : '编辑' }}{{ labels.entity }}</h3>
            <fieldset :disabled="busy">
              <div class="form-grid">
                <label class="field">{{ labels.code }} <span class="required">*</span><input v-model="item.sku_code" required maxlength="60" pattern="SKU-[A-Z0-9][A-Z0-9\-]*" placeholder="SKU-A100"></label>
                <label class="field">{{ labels.name }} <span class="required">*</span><input v-model="item.item_name" required maxlength="200"></label>
                <label class="field span-2">{{ labels.spec }}<input v-model="item.spec" maxlength="300"></label>
                <label class="field">{{ labels.stock }}<input v-model="item.available_stock" type="number" min="0" max="9007199254740991" step="1" required></label>
                <label class="field">{{ labels.moq }}<input v-model="item.moq" type="number" min="1" max="9007199254740991" step="1" required></label>
                <label v-if="labels.textTiming" class="field">{{ labels.timing }}<input v-model="item.completion_time_metric" maxlength="200" placeholder="按实际标准自定义填写完成时间指标"></label>
                <label v-else class="field">{{ labels.timing }}<input v-model="item.lead_time_days" type="number" min="1" max="36500" step="1" placeholder="留空沿用默认"></label>
                <label class="field">{{ labels.cost }}<input v-model="item.unit_cost" type="number" min="0" step="0.01" placeholder="元"></label>
                <label class="field span-2">供货状态<select v-model="item.status"><option v-for="status in options('item_status', true)" :key="status.value" :value="status.value" :disabled="!dictItem('item_status', status.value)?.enabled">{{ status.label }}</option></select></label>
              </div>
              <div class="inline-actions">
                <button type="button" class="btn btn-ghost" @click="itemEditor = null">取消</button>
                <button class="btn btn-primary">保存{{ labels.entity }}</button>
              </div>
            </fieldset>
          </form>
          <div class="table-scroll">
            <table class="inventory-table">
              <thead><tr><th>{{ labels.name }}</th><th class="numeric">{{ labels.stock }}</th><th class="numeric">{{ labels.moq }}</th>
                <th :class="{ numeric: !labels.textTiming }">{{ labels.timing }}</th>
                <th v-if="hasCosts" class="numeric">{{ labels.cost }}</th><th>供货状态</th><th v-if="itemsEditable">操作</th></tr></thead>
              <tbody>
                <tr v-for="row in supplier.items" :key="row.id">
                  <td><strong class="item-name">{{ row.item_name }}</strong><span class="cell-sub"><code :title="labels.code">{{ row.sku_code }}</code><template v-if="row.spec"> · <span :title="labels.spec">{{ row.spec }}</span></template></span></td>
                  <td class="number numeric">{{ Number(row.available_stock).toLocaleString('zh-CN') }}</td>
                  <td class="number numeric">{{ row.moq }}</td>
                  <td v-if="labels.textTiming" class="completion-metric" :title="row.completion_time_metric">{{ row.completion_time_metric || '—' }}</td>
                  <td v-else class="numeric">{{ row.lead_time_days == null ? '—' : row.lead_time_days + ' 天' }}</td>
                  <td v-if="hasCosts" class="numeric">{{ Object.hasOwn(row, 'unit_cost') ? formatMoney(row.unit_cost) : '—' }}</td>
                  <td><span class="status-dot-label"><i :class="['status-dot', statusSemantic(row.status) === 'tight' ? 'is-warning' : statusSemantic(row.status) === 'paused' ? 'is-danger' : 'is-success']"></i>{{ dictName('item_status', row.status) }}</span></td>
                  <td v-if="itemsEditable"><button type="button" class="btn btn-link" :disabled="busy" @click="openItem(row)">编辑</button></td>
                </tr>
                <tr v-if="!supplier.items?.length"><td :colspan="5 + Number(hasCosts) + Number(itemsEditable)" class="empty-state">暂无{{ labels.entity }}</td></tr>
              </tbody>
            </table>
          </div>
        </section>
        <section v-else-if="attachmentsAllowed" id="attachments-panel" role="tabpanel" aria-labelledby="attachments-tab" class="tab-panel">
          <div v-if="attachmentFailed" class="notice notice-warning" role="status">{{ PARTIAL_UPLOAD_MESSAGE }}</div>
          <SupplierAttachments :supplier-id="supplierId" :api="api" :editable="attachmentsEditable" :users="users"
            @uploaded="complete => emit('attachments-uploaded', supplierId, complete)" />
        </section>
      </template>
    </div>
  </OverlayPanel>
</template>

<style scoped>
.drawer-body { overflow:auto; padding:20px 24px 28px; min-height:0; flex:1; color:var(--text,#374151); }
.supplier-hero { display:flex; align-items:flex-start; justify-content:space-between; gap:16px; border-bottom:1px solid var(--border,#EAE6F2); padding-bottom:16px; }
.supplier-hero-text { min-width:0; }.supplier-hero h2 { font-size:18px; margin:4px 0 10px; color:var(--text-primary,#111827); font-weight:650; overflow-wrap:anywhere; }
.eyebrow { font:12px var(--font-mono,ui-monospace,monospace); color:var(--text-secondary,#6B7280); margin:0; }.badge-row{display:flex;flex-wrap:wrap;gap:6px}.badge{border:1px solid var(--border,#EAE6F2);background:var(--surface-secondary,#FAF8FC);color:var(--text-secondary,#6B7280);padding:2px 7px;border-radius:6px;font-size:12px;line-height:1.4}.badge-danger{color:var(--danger,#DC2626);border-color:#fecaca;background:#fff}.badge-warning{color:var(--warning,#B45309);border-color:#fde68a;background:#fff}.badge-info{color:var(--primary,#6A1B9A);border-color:var(--control-border);background:var(--selected,#F3E8FF)}
.detail-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px 20px;padding:16px 0;margin:0;border-bottom:1px solid var(--border,#EAE6F2)}.detail-grid dt{color:var(--text-secondary,#6B7280);font-size:12px;margin-bottom:3px}.detail-grid dd{color:var(--text,#374151);line-height:1.45;margin:0;overflow-wrap:anywhere;font-size:13px;font-variant-numeric:tabular-nums}.management-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:12px 0}.inline-stage{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin-right:auto}.inline-stage label{color:var(--text-secondary,#6B7280);font-size:12px}.inline-stage select{width:130px}.freeze-confirm{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.freeze-confirm span{margin-right:auto}.drawer-tabs{display:flex;flex-wrap:wrap;gap:0 22px;border-bottom:1px solid var(--border,#EAE6F2);margin-top:8px}.drawer-tabs button{border:0;background:transparent;padding:10px 2px;cursor:pointer;display:flex;align-items:center;gap:7px;color:var(--text-secondary,#6B7280);border-bottom:2px solid transparent;font-size:13px}.drawer-tabs button.active{color:var(--primary,#6A1B9A);border-color:var(--primary,#6A1B9A);font-weight:600}.tab-count{font-size:12px;background:var(--surface-secondary,#FAF8FC);border:1px solid var(--border,#EAE6F2);padding:1px 5px;border-radius:6px}.tab-panel{padding-top:14px}.panel-heading{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}.panel-heading h3,.inline-form h3{margin:0;font-size:14px;color:var(--text-primary,#111827);font-weight:600}.inventory-note{margin:3px 0 0;font-size:12px;color:var(--text-muted,#9CA3AF)}.inline-form{padding:14px;background:var(--surface-secondary,#FAF8FC);border:1px solid var(--border,#EAE6F2);border-radius:8px;margin-bottom:14px}.inline-form h3{margin-bottom:12px}fieldset{border:0;padding:0;margin:0;min-width:0}.inline-actions{display:flex;gap:8px;justify-content:flex-end;margin-top:12px}.choice-list{display:flex;gap:8px 15px;flex-wrap:wrap;padding:6px 0}.checkbox-label{display:flex;align-items:center;gap:6px}.checkbox-label input{width:15px;height:15px;min-height:15px;accent-color:var(--primary,#6A1B9A)}
.timeline{list-style:none;padding:0;margin:0}.timeline-item{position:relative;padding:0 0 12px 16px;border-left:1px solid var(--border,#EAE6F2)}.timeline-item:last-child{border-color:transparent}.timeline-dot{position:absolute;left:-4px;top:5px;width:7px;height:7px;border-radius:50%;background:var(--primary,#6A1B9A);border:1px solid var(--surface,#fff)}.timeline-card{border:0;border-bottom:1px solid var(--border,#EAE6F2);border-radius:0;padding:0 0 10px}.timeline-meta{display:flex;align-items:center;flex-wrap:wrap;gap:7px}.timeline-meta strong{font-size:13px;color:var(--text-primary,#111827)}.timeline-meta time{margin-left:auto;color:var(--text-muted,#9CA3AF);font:12px var(--font-mono,ui-monospace,monospace)}.timeline-content{white-space:pre-wrap;line-height:1.55;color:var(--text,#374151);margin:7px 0;overflow-wrap:anywhere;font-size:13px}.timeline-next{overflow-wrap:anywhere;color:var(--text-secondary,#6B7280);font-size:12px;line-height:1.5;margin:6px 0}.timeline-next span{margin-right:7px;color:var(--text-muted,#9CA3AF)}.timeline-footer{display:flex;flex-wrap:wrap;gap:12px;color:var(--text-muted,#9CA3AF);font-size:12px}
.table-scroll{overflow-x:auto}.inventory-table{width:100%;min-width:650px;border-collapse:collapse;text-align:left}.inventory-table th{font-size:12px;color:var(--text-secondary,#6B7280);background:var(--surface-secondary,#FAF8FC);font-weight:500;padding:10px 12px;white-space:nowrap;border-bottom:1px solid var(--border,#EAE6F2)}.inventory-table td{height:44px;padding:6px 12px;border-bottom:1px solid var(--border,#EAE6F2);font-size:13px;white-space:nowrap}.inventory-table td:first-child{min-width:180px;max-width:260px;white-space:normal}.inventory-table strong{color:var(--text-primary,#111827);font-weight:500}.item-name{display:block;font-size:13px;line-height:16px;overflow-wrap:anywhere;white-space:normal}.cell-sub{display:block;color:var(--text-muted,#9CA3AF);font-size:12px;line-height:14px;margin-top:0;overflow-wrap:anywhere;white-space:normal}.cell-sub code{font-family:var(--font-mono,ui-monospace,monospace);color:var(--text-secondary,#6B7280)}.number,.numeric{font-variant-numeric:tabular-nums;text-align:right}.inventory-table th.numeric{text-align:right}.status-dot-label{display:inline-flex;align-items:center;gap:6px;color:var(--text-secondary,#6B7280);font-size:12px}.status-dot{width:6px;height:6px;border-radius:50%;background:var(--success,#15803D)}.status-dot.is-warning{background:var(--warning,#B45309)}.status-dot.is-danger{background:var(--danger,#DC2626)}.required,.text-danger{color:var(--danger,#DC2626)}.notice-success{color:var(--success,#15803D);background:#f0fdf4;border:1px solid #bbf7d0}@media(max-width:740px){.drawer-body{padding:16px}.detail-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.supplier-hero{flex-direction:column}.timeline-meta time{width:100%;margin-left:0}}
.inventory-table .completion-metric { min-width: 132px; max-width: 180px; white-space: normal; overflow-wrap: anywhere; }
.supplier-sub-category { max-width: 100%; white-space: normal; overflow-wrap: anywhere; }
.drawer-tabs { flex-wrap: wrap; }
</style>
