import { features, may, policyFor, pools, stageInfo, statusSemantic } from './product.js'
// The local account switcher uses fixed demo choices, independent of the scoped staff directory.
export const DEMO_ACCOUNT_CHOICES = [
  { employee_code: 'EMP002', role: 'company_leader', name: '晟总' },
  { employee_code: 'EMP003', role: 'company_leader', name: '郭总' },
  { employee_code: 'EMP010', role: 'system_admin', name: '系统管理员' },
  { employee_code: 'EMP004', role: 'ai_expert', name: '岑' },
  { employee_code: 'EMP005', role: 'ai_expert', name: '庞' },
  { employee_code: 'EMP006', role: 'ai_expert', name: '张' },
  { employee_code: 'EMP011', role: 'ai_expert', name: '马' },
]
const roleTitles = { company_leader: '总负责人', system_admin: '系统管理员', ai_expert: 'AI专家' }
const roleOrder = Object.keys(roleTitles)
const staffOrder = new Map(DEMO_ACCOUNT_CHOICES.map((person, index) => [person.employee_code, index]))
const rank = person => roleOrder.includes(person.role) ? roleOrder.indexOf(person.role) : roleOrder.length

export function sortStaff(users) {
  return [...users].sort((left, right) => rank(left) - rank(right) ||
    (staffOrder.get(left.employee_code) ?? staffOrder.size) - (staffOrder.get(right.employee_code) ?? staffOrder.size) ||
    String(left.employee_code).localeCompare(String(right.employee_code)))
}
export const poolOfStage = stage => Object.keys(pools.value).find(pool => pools.value[pool].stages.includes(stage))
export const canSummary = user => may(user, 'read_summary')
export const canAudit = user => may(user, 'audit_logs_read')
export const canCreate = user => may(user, 'create')
export const canOwn = user => may(user, 'eligible_owner')
export const canCollaborate = user => may(user, 'eligible_collaborator')
export const canExport = user => features.value.enable_export && may(user, 'export')
export const canInventory = user => features.value.enable_inventory_ledger && may(user, 'read_inventory')
export function stageAllowed(user, stage) {
  const policy = policyFor(user)
  return may(user, 'read_suppliers') && (policy.row_scope !== 'stage_gated' || policy.visible_from_stages.includes(stage))
}
function inScope(user, supplier) {
  if (!supplier || !stageAllowed(user, supplier.stage)) return false
  const scope = policyFor(user).row_scope
  if (features.value.enable_department_isolation && ['department', 'shared_masked', 'owner_or_collab'].includes(scope)
      && supplier.department_id !== user.department_id) return false
  return scope !== 'owner_or_collab' || user.id === supplier.owner_id || supplier.collaborator_ids?.includes(user.id)
}
function canWrite(user, supplier, permission) {
  const scope = policyFor(user)?.write_scope
  return inScope(user, supplier) && may(user, permission) &&
    (scope === 'all' || (scope === 'owner' && supplier.owner_id === user.id))
}
export const canEdit = (user, supplier) => canWrite(user, supplier, 'edit')
export const canEditItems = (user, supplier) => canWrite(user, supplier, 'edit_items')
export const canFollowup = (user, supplier) => inScope(user, supplier) && may(user, 'followup') &&
  (canWrite(user, supplier, 'followup') || (may(user, 'collaborator_followup_web') && supplier.collaborator_ids?.includes(user.id)))
export const canFreeze = (user, supplier) => inScope(user, supplier) && may(user, 'freeze_web')
export const canAssign = (user, supplier) => inScope(user, supplier) && may(user, 'assign_web')
export function fieldVisible(user, supplier, group) {
  if (group === 'public') return true
  const policy = policyFor(user)
  const fields = supplier.owner_id === user?.id ? policy?.own_field_policy : policy?.other_field_policy
  return Boolean(fields?.[group])
}
export const canReadAttachments = (user, supplier) => features.value.enable_attachments && inScope(user, supplier) &&
  may(user, 'read_attachments') && fieldVisible(user, supplier, 'attachments')
export const canUploadAttachments = (user, supplier) => canReadAttachments(user, supplier) && canWrite(user, supplier, 'upload_attachments')
export const accountName = person => person?.name?.replace(/\s*[（(][^（）()]*[）)]\s*$/u, '').trim() || '—'
export function accountLabel(person) {
  if (!person) return '—'
  const name = accountName(person)
  const title = policyFor(person)?.name || roleTitles[person.role] || person.job_title
  return title && name !== '—' && title !== name ? `${title} · ${name}` : title || name
}
export const personName = (users, id) => accountLabel(users.find(user => user.id === id))
export const formatNumber = value => value === null || value === undefined ? '—' : Number(value).toLocaleString('zh-CN')
export const formatMoney = value => value === null || value === undefined ? '—' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
export function formatDate(value, time = false) {
  if (!value) return '—'
  if (!time) return value.slice(0, 10).replaceAll('-', '.')
  const parsed = new Date(value.endsWith('Z') || /[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`)
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
}
export function badgeClass(value) {
  const stage = stageInfo(value)
  const semantic = statusSemantic(value)
  if (stage?.is_frozen || semantic === 'paused') return 'badge-danger'
  if (stage?.is_risk || semantic === 'tight') return 'badge-warning'
  if (stage?.is_qualified || semantic === 'normal') return 'badge-success'
  return 'badge-muted'
}
