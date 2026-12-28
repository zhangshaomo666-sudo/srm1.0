export const TYPES = ['原材料', '代工生产', '物流仓储', '耗材辅料', '服务外包', '硬件设备']
export const SERVICE_SUB_CATEGORIES = ['法务外包', '财务外包', 'IT外包', '人力资源外包', '咨询服务', '知识产权']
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
export const GRADES = ['A级核心', 'B级常规', 'C级备选', '待评估']
export const POOLS = {
  admission: { label: '准入推进中', stages: ['资质初审', '打样评测', '商务议价'] },
  qualified: { label: '合格供应商池', stages: ['合格准入'] },
  risk: { label: '风险与停用池', stages: ['观察整改', '冻结停用'] },
}
export const STAGES = Object.values(POOLS).flatMap(pool => pool.stages)
export const poolOfStage = stage => Object.keys(POOLS).find(pool => POOLS[pool].stages.includes(stage))
export const QUALIFICATIONS = [
  { value: 'valid', label: '有效' }, { value: 'expiring', label: '即将到期' },
  { value: 'expired', label: '已过期' }, { value: 'missing', label: '待完善' },
]
export const SOURCES = ['行业展会', '主动寻源', '内部推荐', '官网询盘', '招标入库', '其他']
export const METHODS = ['验厂考察', '样品评测', '线上会议', '商务来访', '电话', '微信', '邮件']
export const RESULTS = ['通过', '持续洽谈', '需整改', '待补资料', '准入合格', '暂停合作', '淘汰']
export const ITEM_STATUSES = ['正常供货', '紧张预警', '暂停供货']
export const isLeadership = user => user?.role === 'company_leader'
export const isExpert = user => user?.role === 'ai_expert'
export const isCatalog = user => ['salesperson', 'marketing'].includes(user?.role)
export const isAdmin = user => user?.role === 'system_admin'
export const canSummary = user => isLeadership(user) || isAdmin(user)
export const canAudit = canSummary
export const canCreate = user => isLeadership(user) || isExpert(user)
export function inScope(user, supplier) {
  if (!user || !supplier) return false
  if (canCreate(user) || isCatalog(user)) return true
  return isAdmin(user) && ['qualified', 'risk'].includes(poolOfStage(supplier.stage))
}
export const canEdit = (user, supplier) => inScope(user, supplier) && (isLeadership(user) || (isExpert(user) && supplier.owner_id === user.id))
export const canFollowup = (user, supplier) => inScope(user, supplier) && (
  canEdit(user, supplier) || isAdmin(user) || (isExpert(user) && supplier.collaborator_ids?.includes(user.id))
)
export const canFreeze = (user, supplier) => inScope(user, supplier) && isLeadership(user)
export const canAssign = canFreeze
export const hasSensitive = (user, supplier) => canEdit(user, supplier) || (isAdmin(user) && inScope(user, supplier))
export const accountName = person => person?.name?.replace(/\s*[（(][^（）()]*[）)]\s*$/u, '').trim() || '—'
export function accountLabel(person) {
  if (!person) return '—'
  const name = accountName(person)
  const title = roleTitles[person.role] || person.job_title
  return title && name !== '—' && title !== name ? `${title} · ${name}` : title || name
}
export const personName = (users, id) => accountLabel(users.find(user => user.id === id))
export const formatNumber = value => value === null || value === undefined ? '—' : Number(value).toLocaleString('zh-CN')
export const formatMoney = value => value === null || value === undefined ? '—' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
export function formatDate(value, time = false) {
  if (!value) return '—'
  if (!time) return value.slice(0, 10).replaceAll('-', '.')
  const parsed = new Date(value.endsWith('Z') || /[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`)
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString('zh-CN', { hour12: false })
}
export const badgeClass = value => ['合格准入', '正常供货', '通过', '准入合格', 'A级核心'].includes(value)
  ? 'badge-success' : ['冻结停用', '暂停供货', '已过期', '淘汰'].includes(value)
    ? 'badge-danger' : ['紧张预警', '观察整改', '需整改', '资质临期'].includes(value) ? 'badge-warning' : 'badge-muted'
