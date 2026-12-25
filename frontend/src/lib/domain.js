export const TYPES = ['原材料', '代工生产', '物流仓储', '耗材辅料', '服务外包']
export const SERVICE_SUB_CATEGORIES = ['法务外包', '财务外包', 'IT外包', '人力资源外包', '咨询服务']
// The local account switcher uses fixed demo choices, independent of the scoped staff directory.
export const DEMO_ACCOUNT_CHOICES = [
  ['EMP002', '总经理'], ['EMP003', '采购总监'], ['EMP004', '采购员甲'],
  ['EMP005', '采购员乙'], ['EMP006', '质检支持'], ['EMP008', '一线业务员'], ['EMP010', '系统管理员'],
]
export const GRADES = ['A级核心', 'B级常规', 'C级备选', '待评估']
export const STAGES = ['初次寻源', '资质初审', '打样评测', '商务议价', '合格准入', '观察整改', '冻结停用']
export const SOURCES = ['行业展会', '主动寻源', '内部推荐', '官网询盘', '招标入库', '其他']
export const METHODS = ['验厂考察', '样品评测', '线上会议', '商务来访', '电话', '微信', '邮件']
export const RESULTS = ['通过', '持续洽谈', '需整改', '待补资料', '准入合格', '暂停合作', '淘汰']
export const ITEM_STATUSES = ['正常供货', '紧张预警', '暂停供货']
export const isLeadership = user => ['decision_maker', 'company_leader'].includes(user?.role)
export const canSummary = user => isLeadership(user) || user?.role === 'department_manager'
export const canAudit = user => canSummary(user) || user?.role === 'system_admin'
export const canCreate = user => ['company_leader', 'department_manager', 'buyer'].includes(user?.role)
export const isCatalog = user => ['salesperson', 'marketing'].includes(user?.role)
export const isAdmin = user => user?.role === 'system_admin'
export function inScope(user, supplier) {
  if (!user || !supplier) return false
  if (isLeadership(user) || isCatalog(user)) return true
  if (user.role === 'department_manager') return supplier.department_id === user.department_id
  if (user.role === 'buyer') return supplier.owner_id === user.id || supplier.collaborator_ids?.includes(user.id)
  return user.role === 'presales_support' && supplier.need_support && supplier.support_assignee_id === user.id
}
export const canEdit = (user, supplier) => inScope(user, supplier) && (
  ['company_leader', 'department_manager'].includes(user?.role) || (user?.role === 'buyer' && supplier?.owner_id === user.id)
)
export const canFollowup = (user, supplier) => inScope(user, supplier) && !isCatalog(user) && !isAdmin(user)
export const canFreeze = (user, supplier) => inScope(user, supplier) && canSummary(user)
export const canAssign = (user, supplier) => inScope(user, supplier) && ['company_leader', 'department_manager'].includes(user?.role)
export const hasSensitive = (user, supplier) => inScope(user, supplier) && (
  canSummary(user) || (user?.role === 'buyer' && supplier?.owner_id === user.id)
)
export const accountName = person => person?.name?.replace(/\s*[（(][^（）()]*[）)]\s*$/u, '').trim() || '—'
export const accountLabel = person => [accountName(person), person?.job_title].filter(Boolean).join(' · ')
export const personName = (users, id) => accountName(users.find(user => user.id === id))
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
