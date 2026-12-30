import { computed, shallowRef } from 'vue'

export const product = shallowRef(null)
export const branding = computed(() => product.value?.branding)
export const features = computed(() => product.value?.features ?? {})
export const rules = computed(() => product.value?.rules ?? {})
export const stages = computed(() => product.value?.stages ?? [])
export const pools = computed(() => Object.fromEntries((product.value?.pools ?? []).map(pool =>
  [pool.code, { label: pool.name, stages: pool.stage_codes }])))
export const customFields = computed(() => product.value?.custom_fields ?? [])

export function entries(kind, includeDisabled = false) {
  return (product.value?.dictionaries ?? []).filter(item => item.dict_type === kind && (includeDisabled || item.enabled))
}

export const options = (kind, includeDisabled = false) => entries(kind, includeDisabled)
  .map(item => ({ value: item.code, label: item.name }))
export const dictItem = (kind, code) => entries(kind, true).find(item => item.code === code)
export const dictName = (kind, code) => dictItem(kind, code)?.name ?? code
export const stageInfo = code => stages.value.find(stage => stage.code === code)
export const stageName = code => stageInfo(code)?.name ?? code
export const defaultStage = () => stages.value.find(stage => stage.is_default)?.code
export const defaultItem = kind => entries(kind).find(item => item.attributes.is_default)?.code
export const statuses = semantic => entries('item_status', true).filter(item => item.attributes.semantic === semantic).map(item => item.code)
export const statusSemantic = code => dictItem('item_status', code)?.attributes.semantic
export function customText(value) {
  if (typeof value === 'boolean') return value ? '是' : '否'
  return value ?? '—'
}
export const policyFor = user => product.value?.role_policies.find(policy => policy.code === user?.role)
export const may = (user, permission) => Boolean(policyFor(user)?.permissions.includes(permission))
