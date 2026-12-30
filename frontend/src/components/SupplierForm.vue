<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import OverlayPanel from './OverlayPanel.vue'
import AttachmentPicker from './AttachmentPicker.vue'
import { uploadAttachments } from '../lib/attachments.js'
import { canCreate, canEdit, canAssign, canOwn, canCollaborate, fieldVisible, accountLabel } from '../lib/domain.js'
import { branding, customFields, defaultItem, defaultStage, dictItem, dictName, features, entries, may, options, stageInfo, stageName, stages } from '../lib/product.js'
import CustomFields from './CustomFields.vue'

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
const allowed = computed(() => editing.value ? canEdit(props.user, props.supplier) : canCreate(props.user))
const assignmentAllowed = computed(() => editing.value ? canAssign(props.user, props.supplier) : may(props.user, 'assign_web'))
const purchaserOptions = computed(() => props.users.filter(canOwn))
const supportOptions = computed(() => props.users.filter(canCollaborate))
const collaboratorOptions = computed(() => supportOptions.value.filter(user => user.id !== Number(form.owner_id)))
const regularStages = computed(() => stages.value.filter(stage => !stage.is_frozen))
const category = computed(() => dictItem('category', form.supplier_type))
const serviceTiming = computed(() => category.value?.attributes.timing === 'metric')
const subOptions = computed(() => entries('sub_category').filter(item => item.parent_code === form.supplier_type))
const allSubPresets = computed(() => entries('sub_category', true).filter(item => item.parent_code === form.supplier_type))
const disabledSubPreset = computed(() => {
  const current = props.supplier?.sub_category
  if (!current || form.supplier_type !== props.supplier?.supplier_type) return null
  return allSubPresets.value.find(item => item.code === current && !item.enabled) || null
})
const customSub = computed(() => category.value?.attributes.allow_custom_subcategory)
const visibleFields = computed(() => customFields.value.filter(field =>
  fieldVisible(props.user, { owner_id: editing.value ? props.supplier.owner_id : form.owner_id }, field.field_group)))
const pickAttachments = computed(() => !editing.value && features.value.enable_attachments &&
  ['read_attachments', 'upload_attachments'].every(permission => may(props.user, permission)) &&
  fieldVisible(props.user, { owner_id: form.owner_id }, 'attachments'))

watch(() => props.supplier, value => {
  const original = value || {}
  Object.assign(form, {
    supplier_name: original.supplier_name || '', supplier_type: original.supplier_type || options('category')[0]?.value,
    sub_category: original.sub_category || '', extra_fields: { ...original.extra_fields },
    grade: original.grade || defaultItem('grade'), stage: original.stage || defaultStage(),
    contact_name: original.contact_name || '', contact_info: original.contact_info || '',
    owner_id: original.owner_id || (assignmentAllowed.value ? purchaserOptions.value[0]?.id : props.user?.id),
    collaborator_ids: [...(original.collaborator_ids || [])], source_channel: original.source_channel || options('source_channel')[0]?.value,
    lead_time_days: original.lead_time_days ?? '', payment_terms: original.payment_terms || '',
    estimated_annual_amount: original.estimated_annual_amount ?? '', qualification_expire_at: original.qualification_expire_at || '',
    need_support: Boolean(original.need_support), support_detail: original.support_detail || '',
    support_assignee_id: original.support_assignee_id || '', next_followup_at: original.next_followup_at || '', remark: original.remark || '',
  })
  const matchesEnabled = subOptions.value.some(item => item.code === form.sub_category)
  const matchesDisabledPreset = Boolean(disabledSubPreset.value && disabledSubPreset.value.code === form.sub_category)
  categoryChoice.value = !form.sub_category || matchesEnabled || matchesDisabledPreset || !customSub.value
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
    sub_category: nullableText(form.sub_category),
    grade: form.grade, stage: form.stage, contact_name: String(form.contact_name || '').trim(),
    contact_info: String(form.contact_info || '').trim(), source_channel: form.source_channel,
    lead_time_days: serviceTiming.value || form.lead_time_days === '' ? null : Number(form.lead_time_days),
    payment_terms: nullableText(form.payment_terms), estimated_annual_amount: form.estimated_annual_amount === '' ? null : String(form.estimated_annual_amount),
    need_support: Boolean(form.need_support),
    support_detail: nullableText(form.support_detail),
    next_followup_at: form.next_followup_at || null, remark: nullableText(form.remark),
  }
  if (features.value.enable_qualification_tracking) data.qualification_expire_at = form.qualification_expire_at || null
  if (assignmentAllowed.value) data.support_assignee_id = form.support_assignee_id ? Number(form.support_assignee_id) : null
  if (!editing.value && assignmentAllowed.value) {
    data.owner_id = Number(form.owner_id)
    data.collaborator_ids = [...form.collaborator_ids]
  }
  return data
}
function validate(data) {
  if (!data.supplier_name || !data.contact_name || !data.contact_info) throw new Error('请填写名称、联系人和联系方式')
  if (categoryChoice.value === customCategory) {
    if (!data.sub_category) throw new Error('请填写自定义二级分类')
    const lowered = data.sub_category.trim().toLowerCase()
    if (allSubPresets.value.some(item => item.code.trim().toLowerCase() === lowered || item.name.trim().toLowerCase() === lowered)) {
      throw new Error('自定义二级分类不得与同大类已有预设重名，请直接选择预设项')
    }
  }
  if (data.lead_time_days !== null && (!Number.isInteger(data.lead_time_days) || data.lead_time_days <= 0 || data.lead_time_days > 36500)) throw new Error('交期应为 1–36500 的整数')
  if (data.estimated_annual_amount !== null && !/^\d{1,14}(\.\d{1,2})?$/.test(data.estimated_annual_amount)) throw new Error('年采金额应为非负数，最多两位小数')
  if (data.need_support && !data.support_detail) throw new Error('需要支持时请填写支持事项')
  if (!editing.value && assignmentAllowed.value && !purchaserOptions.value.some(user => user.id === data.owner_id)) throw new Error('请选择有效负责人')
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
    const custom = Object.fromEntries(visibleFields.value.flatMap(({ code }) => {
      const value = form.extra_fields[code] ?? null
      return (props.supplier?.extra_fields?.[code] ?? null) === value ? [] : [[code, value]]
    }))
    if (Object.keys(custom).length) data.extra_fields = custom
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
    if (selectedId === null && pickAttachments.value && files.value.length) {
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
  <OverlayPanel :title="`${editing ? '编辑' : '新建'}${branding.entity_label}`" :close-disabled="busy" @close="emit('close')">
    <template #subtitle><p v-if="editing" class="form-subtitle">{{ supplier.supplier_code }}</p></template>
    <form class="supplier-form" @submit.prevent="save">
      <div class="modal-body">
        <div v-if="!allowed" class="notice notice-error" role="alert">无操作权限</div>
        <fieldset v-else :disabled="busy">
          <h3 class="section-title">基础档案</h3>
          <div class="form-grid">
            <label class="field span-2">供应商名称 <span class="required">*</span><input v-model="form.supplier_name" name="supplier_name" autocomplete="organization" maxlength="200" required placeholder="输入企业全称"></label>
            <label class="field">供应类别 <span class="required">*</span><select v-model="form.supplier_type" name="supplier_type" @change="clearSubCategory"><option v-if="category && !category.enabled" :value="form.supplier_type" disabled>{{ category.name }}</option><option v-for="type in options('category')" :key="type.value" :value="type.value">{{ type.label }}</option></select></label>
            <template v-if="subOptions.length || customSub || disabledSubPreset">
              <label class="field">二级分类
                <select v-model="categoryChoice" @change="selectSubCategory">
                  <option value="">请选择二级分类</option>
                  <option v-if="disabledSubPreset" :value="disabledSubPreset.code" disabled>{{ disabledSubPreset.name }}（已停用）</option>
                  <option v-else-if="categoryChoice && categoryChoice !== customCategory && !customSub && !subOptions.some(item => item.code === categoryChoice)" :value="categoryChoice" disabled>{{ dictName('sub_category', categoryChoice) }}</option>
                  <option v-for="item in subOptions" :key="item.code" :value="item.code">{{ item.name }}</option>
                  <option v-if="customSub" :value="customCategory">自定义填写…</option>
                </select>
              </label>
              <label v-if="categoryChoice === customCategory" class="field span-2">自定义二级分类
                <input v-model="form.sub_category" maxlength="100" required placeholder="输入自定义二级分类（不可与同大类预设重名）" />
              </label>
            </template>
            <label class="field">供应等级<select v-model="form.grade" name="grade"><option v-for="grade in options('grade', true)" :key="grade.value" :value="grade.value" :disabled="!dictItem('grade', grade.value)?.enabled">{{ grade.label }}</option></select></label>
            <label class="field">合作阶段<select v-model="form.stage" name="stage"><option v-if="stageInfo(form.stage)?.is_frozen" :value="form.stage" disabled>{{ stageName(form.stage) }}</option><option v-for="stage in regularStages" :key="stage.code" :value="stage.code">{{ stage.name }}</option></select></label>
            <label class="field">寻源渠道<select v-model="form.source_channel" name="source_channel"><option v-for="source in options('source_channel', true)" :key="source.value" :value="source.value" :disabled="!dictItem('source_channel', source.value)?.enabled">{{ source.label }}</option></select></label>
            <label class="field">联系人 <span class="required">*</span><input v-model="form.contact_name" name="contact_name" maxlength="100" required placeholder="姓名 / 职务"></label>
            <label class="field">联系方式 <span class="required">*</span><input v-model="form.contact_info" name="contact_info" maxlength="200" required placeholder="电话、微信或邮箱"></label>
            <label v-if="!editing && assignmentAllowed" class="field">采购负责人 <span class="required">*</span><select v-model="form.owner_id" name="owner_id" required><option v-for="person in purchaserOptions" :key="person.id" :value="person.id">{{ accountLabel(person) }}</option></select></label>
            <div v-if="!editing && assignmentAllowed" class="field span-2"><span>协作人员</span><div class="choice-list"><label v-for="person in collaboratorOptions" :key="person.id" class="checkbox-label"><input v-model="form.collaborator_ids" type="checkbox" :value="person.id">{{ accountLabel(person) }}</label><span v-if="!collaboratorOptions.length" class="muted">暂无可选人员</span></div></div>
          </div>
          <h3 class="section-title">合作条件</h3>
          <div class="form-grid">
            <label v-if="!serviceTiming" class="field">默认交期 / 天<input v-model="form.lead_time_days" name="lead_time_days" type="number" min="1" max="36500" step="1" placeholder="未维护"></label>
            <label class="field">年采金额 / {{ branding.currency_symbol }}<input v-model="form.estimated_annual_amount" name="estimated_annual_amount" type="number" min="0" step="0.01" placeholder="未维护"></label>
            <label class="field span-2">结算条款<input v-model="form.payment_terms" name="payment_terms" maxlength="300" placeholder="例如：月结30天"></label>
            <label v-if="features.enable_qualification_tracking" class="field">资质到期<input v-model="form.qualification_expire_at" name="qualification_expire_at" type="date"></label>
            <label class="field">下次跟进<input v-model="form.next_followup_at" name="next_followup_at" type="date"></label>
          </div>
          <h3 class="section-title">内部协同</h3>
          <div class="form-grid">
            <label class="checkbox-label span-2"><input v-model="form.need_support" type="checkbox" name="need_support">需要内部支持</label>
            <label v-if="form.need_support" class="field span-2">支持事项 <span class="required">*</span><textarea v-model="form.support_detail" name="support_detail" :required="form.need_support" maxlength="10000" rows="2" placeholder="填写待评审或协助事项"></textarea></label>
            <label v-if="form.need_support && assignmentAllowed" class="field span-2">支持人员<select v-model="form.support_assignee_id" name="support_assignee_id"><option value="">待指派</option><option v-for="person in supportOptions" :key="person.id" :value="person.id">{{ accountLabel(person) }}</option></select></label>
            <label class="field span-2">内部备注<textarea v-model="form.remark" name="remark" rows="2" maxlength="10000" placeholder="报价、风险或验厂备注"></textarea></label>
          </div>
          <template v-if="visibleFields.length">
            <h3 class="section-title">扩展信息</h3>
            <div class="form-grid"><CustomFields v-model="form.extra_fields" :fields="visibleFields" /></div>
          </template>
          <template v-if="pickAttachments">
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
