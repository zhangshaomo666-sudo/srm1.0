<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import OverlayPanel from './OverlayPanel.vue'
import AttachmentPicker from './AttachmentPicker.vue'
import { uploadAttachments } from '../lib/attachments.js'
import { TYPES, GRADES, STAGES, SOURCES, SERVICE_SUB_CATEGORIES, canEdit, canAssign, accountLabel } from '../lib/domain.js'

const props = defineProps({ supplier: { type: Object, default: null }, user: Object, users: { type: Array, default: () => [] }, api: Object })
const emit = defineEmits(['close', 'saved'])
const form = reactive({})
const customCategory = '__custom__'
const categoryChoice = ref('')
const files = ref([])
const attachmentCategory = ref('资格证明')
const uploading = ref(false)
const error = ref(''), busy = ref(false), checking = ref(false), duplicates = ref(null), approvedSignature = ref('')
let baseline = {}, alive = true
onBeforeUnmount(() => { alive = false })
const editing = computed(() => Boolean(props.supplier?.id))
const allowed = computed(() => editing.value ? canEdit(props.user, props.supplier) : ['company_leader', 'department_manager', 'buyer'].includes(props.user?.role))
const assignmentAllowed = computed(() => editing.value ? canAssign(props.user, props.supplier) : ['company_leader', 'department_manager'].includes(props.user?.role))
const purchaserOptions = computed(() => props.users.filter(user => user.is_active !== false && ['buyer', 'department_manager'].includes(user.role)
  && (props.user?.role !== 'buyer' || user.id === props.user.id)
  && (props.user?.role !== 'department_manager' || user.department_id === props.user.department_id)))
const collaboratorOptions = computed(() => purchaserOptions.value.filter(user => user.role === 'buyer' && user.id !== Number(form.owner_id)))
const supportOptions = computed(() => props.users.filter(user => user.is_active !== false && user.role === 'presales_support'))
const regularStages = computed(() => STAGES.filter(stage => stage !== '冻结停用'))

watch(() => props.supplier, value => {
  const original = value || {}
  Object.assign(form, {
    supplier_name: original.supplier_name || '', supplier_type: original.supplier_type || TYPES[0],
    sub_category: original.sub_category || '',
    grade: original.grade || '待评估', stage: original.stage || '初次寻源',
    contact_name: original.contact_name || '', contact_info: original.contact_info || '',
    owner_id: original.owner_id || purchaserOptions.value[0]?.id || props.user?.id,
    collaborator_ids: [...(original.collaborator_ids || [])], source_channel: original.source_channel || SOURCES[0],
    lead_time_days: original.lead_time_days ?? '', payment_terms: original.payment_terms || '',
    estimated_annual_amount: original.estimated_annual_amount ?? '', qualification_expire_at: original.qualification_expire_at || '',
    need_support: Boolean(original.need_support), support_detail: original.support_detail || '',
    support_assignee_id: original.support_assignee_id || '', next_followup_at: original.next_followup_at || '', remark: original.remark || '',
  })
  categoryChoice.value = !form.sub_category || SERVICE_SUB_CATEGORIES.includes(form.sub_category)
    ? form.sub_category : customCategory
  baseline = buildPayload()
}, { immediate: true })
watch(form, () => { duplicates.value = null; approvedSignature.value = ''; error.value = '' }, { deep: true })
watch(() => form.owner_id, () => { form.collaborator_ids = form.collaborator_ids.filter(id => id !== Number(form.owner_id)) })

function nullableText(value) { return String(value || '').trim() || null }
function clearSubCategory() { categoryChoice.value = ''; form.sub_category = '' }
function selectSubCategory() { form.sub_category = categoryChoice.value === customCategory ? '' : categoryChoice.value }
function buildPayload() {
  const data = {
    supplier_name: String(form.supplier_name || '').trim(), supplier_type: form.supplier_type,
    sub_category: form.supplier_type === '服务外包' ? nullableText(form.sub_category) : null,
    grade: form.grade, stage: form.stage, contact_name: String(form.contact_name || '').trim(),
    contact_info: String(form.contact_info || '').trim(), source_channel: form.source_channel,
    lead_time_days: form.supplier_type === '服务外包' || form.lead_time_days === '' ? null : Number(form.lead_time_days),
    payment_terms: nullableText(form.payment_terms), estimated_annual_amount: form.estimated_annual_amount === '' ? null : String(form.estimated_annual_amount),
    qualification_expire_at: form.qualification_expire_at || null, need_support: Boolean(form.need_support),
    support_detail: nullableText(form.support_detail), support_assignee_id: form.support_assignee_id ? Number(form.support_assignee_id) : null,
    next_followup_at: form.next_followup_at || null, remark: nullableText(form.remark),
  }
  if (!editing.value && assignmentAllowed.value) {
    data.owner_id = Number(form.owner_id)
    data.collaborator_ids = [...form.collaborator_ids]
  }
  return data
}
function validate(data) {
  if (!data.supplier_name || !data.contact_name || !data.contact_info) throw new Error('请填写名称、联系人和联系方式')
  if (data.lead_time_days !== null && (!Number.isInteger(data.lead_time_days) || data.lead_time_days <= 0 || data.lead_time_days > 36500)) throw new Error('交期应为 1–36500 的整数')
  if (data.estimated_annual_amount !== null && !/^\d{1,14}(\.\d{1,2})?$/.test(data.estimated_annual_amount)) throw new Error('年采金额应为非负数，最多两位小数')
  if (data.need_support && !data.support_detail) throw new Error('需要支持时请填写支持事项')
  if (!editing.value && assignmentAllowed.value && !purchaserOptions.value.some(user => user.id === data.owner_id)) throw new Error('请选择有效采购负责人')
}
async function save() {
  if (!allowed.value || busy.value) return
  const selectedId = props.supplier?.id ?? null
  const selectedUser = props.user?.employee_code ?? props.user?.id
  const selectedApi = props.api
  const stillCurrent = () => alive && selectedApi === props.api
    && selectedId === (props.supplier?.id ?? null)
    && selectedUser === (props.user?.employee_code ?? props.user?.id)
    && allowed.value
  error.value = ''
  busy.value = true
  try {
    const all = buildPayload()
    validate(all)
    const data = editing.value ? Object.fromEntries(Object.entries(all).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(baseline[key]))) : all
    if (editing.value && !Object.keys(data).length) { error.value = '尚无内容变更'; return }
    const signature = JSON.stringify(data)
    if (('supplier_name' in data || 'contact_info' in data) && approvedSignature.value !== signature) {
      checking.value = true
      const result = await selectedApi.get('/suppliers/duplicates', {
        supplier_name: data.supplier_name, contact_info: data.contact_info, exclude_id: selectedId,
      })
      if (!stillCurrent()) return
      checking.value = false
      if (result.matches?.length || result.restricted_match) { duplicates.value = result; approvedSignature.value = signature; return }
    }
    if (!stillCurrent()) return
    const row = selectedId ? await selectedApi.patch(`/suppliers/${selectedId}`, data) : await selectedApi.post('/suppliers', data)
    if (!stillCurrent()) return
    let attachmentFailed = false
    if (selectedId === null && files.value.length) {
      uploading.value = true
      try { attachmentFailed = (await uploadAttachments(selectedApi, row.id, files.value, attachmentCategory.value)).length > 0 }
      catch { attachmentFailed = true }
    }
    if (stillCurrent()) emit('saved', row, attachmentFailed)
  } catch (failure) { if (alive && failure.name !== 'AbortError') error.value = failure.message || '保存失败，请重试' }
  finally { if (alive) { busy.value = false; checking.value = false; uploading.value = false } }
}
</script>

<template>
  <OverlayPanel :title="editing ? '编辑供应商' : '新建供应商'" :close-disabled="busy" @close="emit('close')">
    <template #subtitle><p v-if="editing" class="form-subtitle">{{ supplier.supplier_code }}</p></template>
    <form class="supplier-form" @submit.prevent="save">
      <div class="modal-body">
        <div v-if="!allowed" class="notice notice-error" role="alert">无操作权限</div>
        <fieldset v-else :disabled="busy">
          <h3 class="section-title">基础档案</h3>
          <div class="form-grid">
            <label class="field span-2">供应商名称 <span class="required">*</span><input v-model="form.supplier_name" name="supplier_name" autocomplete="organization" maxlength="200" required placeholder="输入企业全称"></label>
            <label class="field">供应类别 <span class="required">*</span><select v-model="form.supplier_type" name="supplier_type" @change="clearSubCategory"><option v-for="type in TYPES" :key="type">{{ type }}</option></select></label>
            <template v-if="form.supplier_type === '服务外包'">
              <label class="field">二级分类
                <select v-model="categoryChoice" @change="selectSubCategory">
                  <option value="">请选择二级分类</option>
                  <option v-for="category in SERVICE_SUB_CATEGORIES" :key="category">{{ category }}</option>
                  <option :value="customCategory">自定义填写…</option>
                </select>
              </label>
              <label v-if="categoryChoice === customCategory" class="field span-2">自定义二级分类
                <input v-model="form.sub_category" maxlength="100" required placeholder="输入自定义二级分类" />
              </label>
            </template>
            <label class="field">供应等级<select v-model="form.grade" name="grade"><option v-for="grade in GRADES" :key="grade">{{ grade }}</option></select></label>
            <label class="field">合作阶段<select v-model="form.stage" name="stage"><option v-if="form.stage === '冻结停用'" disabled>冻结停用</option><option v-for="stage in regularStages" :key="stage">{{ stage }}</option></select></label>
            <label class="field">寻源渠道<select v-model="form.source_channel" name="source_channel"><option v-for="source in SOURCES" :key="source">{{ source }}</option></select></label>
            <label class="field">联系人 <span class="required">*</span><input v-model="form.contact_name" name="contact_name" maxlength="100" required placeholder="姓名 / 职务"></label>
            <label class="field">联系方式 <span class="required">*</span><input v-model="form.contact_info" name="contact_info" maxlength="200" required placeholder="电话、微信或邮箱"></label>
            <label v-if="!editing && assignmentAllowed" class="field">采购负责人 <span class="required">*</span><select v-model="form.owner_id" name="owner_id" required><option v-for="person in purchaserOptions" :key="person.id" :value="person.id">{{ accountLabel(person) }}</option></select></label>
            <div v-if="!editing && assignmentAllowed" class="field span-2"><span>协作采购</span><div class="choice-list"><label v-for="person in collaboratorOptions" :key="person.id" class="checkbox-label"><input v-model="form.collaborator_ids" type="checkbox" :value="person.id">{{ accountLabel(person) }}</label><span v-if="!collaboratorOptions.length" class="muted">暂无可选人员</span></div></div>
          </div>
          <h3 class="section-title">合作条件</h3>
          <div class="form-grid">
            <label v-if="form.supplier_type !== '服务外包'" class="field">默认交期 / 天<input v-model="form.lead_time_days" name="lead_time_days" type="number" min="1" max="36500" step="1" placeholder="未维护"></label>
            <label class="field">年采金额 / 万元<input v-model="form.estimated_annual_amount" name="estimated_annual_amount" type="number" min="0" step="0.01" placeholder="未维护"></label>
            <label class="field span-2">结算条款<input v-model="form.payment_terms" name="payment_terms" maxlength="300" placeholder="例如：月结30天"></label>
            <label class="field">资质到期<input v-model="form.qualification_expire_at" name="qualification_expire_at" type="date"></label>
            <label class="field">下次跟进<input v-model="form.next_followup_at" name="next_followup_at" type="date"></label>
          </div>
          <h3 class="section-title">内部协同</h3>
          <div class="form-grid">
            <label class="checkbox-label span-2"><input v-model="form.need_support" type="checkbox" name="need_support">需要内部支持</label>
            <label v-if="form.need_support" class="field span-2">支持事项 <span class="required">*</span><textarea v-model="form.support_detail" name="support_detail" :required="form.need_support" maxlength="10000" rows="2" placeholder="填写待评审或协助事项"></textarea></label>
            <label v-if="form.need_support" class="field span-2">支持人员<select v-model="form.support_assignee_id" name="support_assignee_id"><option value="">待指派</option><option v-for="person in supportOptions" :key="person.id" :value="person.id">{{ accountLabel(person) }}</option></select></label>
            <label class="field span-2">内部备注<textarea v-model="form.remark" name="remark" rows="2" maxlength="10000" placeholder="报价、风险或验厂备注"></textarea></label>
          </div>
          <template v-if="!editing">
            <h3 class="section-title">资质与附件</h3>
            <AttachmentPicker v-model:files="files" v-model:category="attachmentCategory" />
          </template>
        </fieldset>
        <div v-if="duplicates" class="notice notice-warning" role="status">
          <strong>发现查重提醒</strong>
          <ul v-if="duplicates.matches?.length" class="duplicate-list"><li v-for="row in duplicates.matches" :key="row.id">{{ row.supplier_name }} <span class="muted">{{ row.supplier_code }}</span></li></ul>
          <p v-if="duplicates.restricted_match">存在重复记录，请联系采购负责人核对。</p>
          <p>请核对后继续，重复信息无法保存。</p>
        </div>
        <div v-if="error" class="notice notice-error" role="alert">{{ error }}</div>
      </div>
      <footer class="modal-footer"><button type="button" class="btn btn-ghost" :disabled="busy" @click="emit('close')">取消</button><button v-if="allowed" class="btn btn-primary" type="submit" :disabled="busy">{{ checking ? '查重中' : uploading ? '上传附件中' : busy ? '保存中' : duplicates ? '继续保存' : '保存档案' }}</button></footer>
    </form>
  </OverlayPanel>
</template>

<style scoped>
.supplier-form { display: flex; flex-direction: column; min-height: 0; color: var(--text,#374151); }
fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
.form-subtitle { margin: 3px 0 0; color: var(--text-secondary,#6B7280); font: 12px var(--font-mono,ui-monospace,monospace); }
.section-title { font-size: 14px; margin: 18px 0 10px; color: var(--text-primary,#111827); font-weight:600; }
.section-title:first-child { margin-top: 0; }
.required { color: var(--danger,#DC2626); }
.choice-list { display: flex; flex-wrap: wrap; gap: 8px 14px; padding: 6px 0; }
.checkbox-label { display: inline-flex; align-items: center; gap: 7px; font-size: 13px; }
.checkbox-label input { width: 15px; height: 15px; min-height: 15px; accent-color: var(--primary,#6A1B9A); }
.duplicate-list { padding-left: 18px; margin: 6px 0; line-height: 1.6; }
.notice { display: block; }
.notice p { margin: 5px 0 0; }
.form-hint { margin-right: auto; font-size: 12px; }
</style>
