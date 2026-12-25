<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import Icon from './components/Icon.vue'
import SidebarNav from './components/SidebarNav.vue'
import InventoryLedger from './components/InventoryLedger.vue'
import DashboardCharts from './components/DashboardCharts.vue'
import AuditLog from './components/AuditLog.vue'
import SupplierForm from './components/SupplierForm.vue'
import SupplierDrawer from './components/SupplierDrawer.vue'
import { createApi, isAbort } from './lib/api.js'
import { fetchAllPages, filterSuppliers } from './lib/collections.js'
import { combineCsv } from './lib/csv.js'
import { PARTIAL_UPLOAD_MESSAGE } from './lib/attachments.js'
import { catalogLabels } from './lib/catalogLabels.js'
import { TYPES, GRADES, STAGES, SERVICE_SUB_CATEGORIES, DEMO_ACCOUNT_CHOICES, canSummary, canAudit, canCreate, isCatalog, isAdmin,
  canEdit, badgeClass, formatDate, formatMoney, personName, accountName, accountLabel } from './lib/domain.js'

const employeeCode = ref('EMP003')
const users = ref([])
const user = computed(() => users.value.find(item => item.employee_code === employeeCode.value))
const activeView = ref('overview')
const emptyFilters = () => ({
  keyword: '', supplier_type: '', sub_category: '', stage: '', grade: '', owner_id: '',
  qualification_status: '', overdue: false, low_stock: false, need_support: false,
})
const filters = reactive(emptyFilters())
const appliedFilters = computed(() => queryFilters())
const page = ref(1)
const pageSize = ref(20)
const allSuppliers = ref([])
const supplierTotal = ref(null)
const summary = ref(null)
const alerts = ref(null)
const inventoryRows = ref([])
const inventoryLoaded = ref(false)
const inventoryLoading = ref(false)
const inventoryError = ref('')
const inventoryKeyword = ref('')
const inventoryLowStock = ref(false)
const loading = ref(false)
const loadingUser = ref(false)
const error = ref('')
const toast = ref('')
const selectedId = ref(null)
const failedAttachmentSupplierId = ref(null)
const formState = ref(null)
const refreshToken = ref(0)
const exporting = ref(false)
let toastTimer
let controller = new AbortController()
const api = ref(createApi(employeeCode.value, controller.signal))
let identityVersion = 0; let requestVersion = 0; let inventoryVersion = 0

const canManage = computed(() => canSummary(user.value))
const showInternalFilters = computed(() => user.value && !isCatalog(user.value))
const showOwnerOptions = computed(() => canManage.value || user.value?.role === 'buyer')
const filteredSuppliers = computed(() => filterSuppliers(allSuppliers.value, appliedFilters.value))
const total = computed(() => filteredSuppliers.value.length)
const suppliers = computed(() => filteredSuppliers.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const hasFilters = computed(() => Object.values(filters).some(Boolean))
const ownerOptions = computed(() => users.value.filter(item => ['buyer', 'department_manager'].includes(item.role)
  && (user.value?.role !== 'department_manager' || item.department_id === user.value.department_id)))
const navCounts = computed(() => ({ total: supplierTotal.value,
  qualification: alerts.value ? alerts.value.qualification_expiring.length + alerts.value.qualification_expired.length : null,
  lowStock: alerts.value?.tight_inventory?.length ?? null, overdue: alerts.value?.overdue?.length ?? null }))
const workspaceViews = { overview: '供应总览', suppliers: '供应商名录', inventory: '供货与库存台账', alerts: '预警总览', audit: '审计日志' }
const visibleViews = computed(() => user.value && Object.entries(workspaceViews).filter(([view]) =>
  view === 'audit' ? canAudit(user.value) : !isAdmin(user.value)))
const viewName = computed(() => workspaceViews[activeView.value])
const subCategories = computed(() => [...new Set([
  ...SERVICE_SUB_CATEGORIES, ...allSuppliers.value.map(row => row.sub_category).filter(Boolean),
])])
const overviewKpis = computed(() => {
  if (summary.value && canManage.value) return [
    { label: '供应商', value: summary.value.total, unit: '家', target: { view: 'suppliers' } },
    { label: '合格准入', value: summary.value.qualified_count, unit: '家', target: { view: 'suppliers', stage: '合格准入' } },
    { label: 'A级占比', value: Math.round(summary.value.a_grade_ratio * 100), unit: '%', target: { view: 'suppliers', grade: 'A级核心' } },
    { label: '预估年采额', value: formatMoney(summary.value.estimated_annual_amount), unit: '万元' },
    { label: '资质预警', value: navCounts.value.qualification ?? '—', unit: '家', warning: true, target: { view: 'suppliers', qualification_status: 'alert' } },
    { label: '库存紧张', value: navCounts.value.lowStock ?? '—', unit: '项', warning: true, target: { view: 'inventory', low_stock: true } },
  ]
  return [
    { label: '供应商', value: supplierTotal.value ?? '—', unit: '家', target: { view: 'suppliers' } },
    { label: '逾期跟进', value: navCounts.value.overdue ?? '—', unit: '家', warning: true, target: { view: 'suppliers', overdue: true } },
    { label: '资质预警', value: navCounts.value.qualification ?? '—', unit: '家', warning: true, target: { view: 'suppliers', qualification_status: 'alert' } },
    { label: '库存紧张', value: navCounts.value.lowStock ?? '—', unit: '项', warning: true, target: { view: 'inventory', low_stock: true } },
  ]
})
const directoryKpis = computed(() => [
  { label: '供应商', value: total.value, unit: '家' },
  { label: '合格准入', value: filteredSuppliers.value.filter(row => row.stage === '合格准入').length, unit: '家' },
  { label: '资质预警', value: filteredSuppliers.value.filter(row => ['expired', 'expiring'].includes(row.qualification_status)).length, unit: '家', warning: true },
  { label: '逾期跟进', value: filteredSuppliers.value.filter(row => row.followup_overdue).length, unit: '家', warning: true },
])
const alertGroups = computed(() => [
  { title: '资质预警', count: navCounts.value.qualification, target: { view: 'suppliers', qualification_status: 'alert' }, rows: [...(alerts.value?.qualification_expired || []), ...(alerts.value?.qualification_expiring || [])].slice(0, 5), kind: 'qualification' },
  { title: '低库存预警', count: navCounts.value.lowStock, target: { view: 'inventory', low_stock: true }, rows: alerts.value?.tight_inventory?.slice(0, 5) || [], kind: 'inventory' },
  { title: '逾期跟进', count: navCounts.value.overdue, target: { view: 'suppliers', overdue: true }, rows: alerts.value?.overdue?.slice(0, 5) || [], kind: 'overdue' },
])

function notify(message) { toast.value = message; clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.value = '' }, 4000) }
function queryFilters() {
  const values = { ...filters, keyword: filters.keyword.trim() }
  if (!showOwnerOptions.value) delete values.owner_id
  if (!showInternalFilters.value) delete values.need_support
  return Object.fromEntries(Object.entries(values).filter(([, value]) => Boolean(value)))
}
async function loadData() {
  if (!user.value || isAdmin(user.value)) return
  const version = ++requestVersion; const identity = identityVersion; const currentApi = api.value
  loading.value = true; error.value = ''
  const queries = [fetchAllPages(currentApi, '/suppliers'), currentApi.get('/suppliers/alerts')]
  if (canManage.value) queries.push(currentApi.get('/suppliers/summary'))
  const results = await Promise.allSettled(queries)
  if (version !== requestVersion || identity !== identityVersion) return
  if (results[0].status === 'fulfilled') { allSuppliers.value = results[0].value.items; supplierTotal.value = results[0].value.total }
  else if (!isAbort(results[0].reason)) { allSuppliers.value = []; supplierTotal.value = null; error.value = results[0].reason.message || '连接失败，请稍后重试' }
  alerts.value = results[1].status === 'fulfilled' ? results[1].value : null
  summary.value = canManage.value && results[2]?.status === 'fulfilled' ? results[2].value : null
  const extraError = results.slice(1).find(result => result.status === 'rejected' && !isAbort(result.reason))
  if (extraError && !error.value) error.value = `部分数据未加载：${extraError.reason.message}`
  loading.value = false
}
async function loadInventory(force = false) {
  if (!user.value || isAdmin(user.value) || (inventoryLoaded.value && !force)) return
  const version = ++inventoryVersion; const identity = identityVersion; const currentApi = api.value
  inventoryLoading.value = true; inventoryError.value = ''
  try {
    const data = await fetchAllPages(currentApi, '/suppliers/inventory')
    if (version !== inventoryVersion || identity !== identityVersion) return
    inventoryRows.value = data.items; inventoryLoaded.value = true
  } catch (cause) {
    if (version === inventoryVersion && identity === identityVersion && !isAbort(cause)) { inventoryRows.value = []; inventoryLoaded.value = false; inventoryError.value = cause.message || '库存加载失败' }
  } finally { if (version === inventoryVersion && identity === identityVersion) inventoryLoading.value = false }
}
function refreshInventory() { return Promise.all([loadInventory(true), loadData()]) }
async function changeIdentity() {
  const version = ++identityVersion; requestVersion++; inventoryVersion++
  controller.abort(); controller = new AbortController(); api.value = createApi(employeeCode.value, controller.signal)
  users.value = []
  allSuppliers.value = []; summary.value = null; alerts.value = null; supplierTotal.value = null
  inventoryRows.value = []; inventoryLoaded.value = false; inventoryError.value = ''; inventoryLoading.value = false
  inventoryKeyword.value = ''; inventoryLowStock.value = false
  selectedId.value = null; formState.value = null; error.value = ''; toast.value = ''; exporting.value = false
  failedAttachmentSupplierId.value = null; resetFilters(); loading.value = false; loadingUser.value = true
  try {
    const directory = await api.value.get('/users')
    if (version !== identityVersion) return
    users.value = directory
    if (!user.value) throw new Error('账号不可用，请重新选择')
    if (isAdmin(user.value)) activeView.value = 'audit'
    else if (activeView.value === 'audit' && !canAudit(user.value)) activeView.value = 'overview'
    await Promise.all([loadData(), activeView.value === 'inventory' ? loadInventory() : Promise.resolve()])
  } catch (cause) { if (!isAbort(cause) && version === identityVersion) error.value = cause.message || '连接失败，请稍后重试' }
  finally { if (version === identityVersion) loadingUser.value = false }
}
function resetFilters() { Object.assign(filters, emptyFilters()); page.value = 1 }
function changePage(next) { page.value = next }
function navigate(target) {
  if (!visibleViews.value?.some(([view]) => view === target.view)) return
  selectedId.value = null; formState.value = null
  activeView.value = target.view
  if (target.view === 'suppliers' && Object.keys(target).length > 1) {
    const { view, ...conditions } = target
    Object.assign(filters, emptyFilters(), conditions)
  }
  if (target.view === 'inventory') {
    if (target.low_stock) { inventoryLowStock.value = true; inventoryKeyword.value = '' }
    loadInventory()
  }
}
async function exportCsv() {
  if (!canManage.value || exporting.value) return
  const identity = identityVersion; exporting.value = true
  try {
    const params = { ...appliedFilters.value }
    const qualifications = params.qualification_status === 'alert' ? ['expired', 'expiring'] : [params.qualification_status || null]
    delete params.qualification_status
    const requests = qualifications.map(qualification_status => api.value.export({ ...params, ...(qualification_status ? { qualification_status } : {}) }))
    const blob = await combineCsv(await Promise.all(requests))
    if (identity !== identityVersion) return
    const url = URL.createObjectURL(blob); const anchor = document.createElement('a')
    anchor.href = url; anchor.download = `供应商名录-${new Date().toISOString().slice(0, 10)}.csv`; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); notify('导出成功')
  } catch (cause) { if (!isAbort(cause) && identity === identityVersion) notify(cause.message || '导出失败') }
  finally { if (identity === identityVersion) exporting.value = false }
}
function saved(row, failedAttachments) {
  formState.value = null
  refreshToken.value++
  failedAttachmentSupplierId.value = failedAttachments ? row.id : null
  notify(failedAttachments ? PARTIAL_UPLOAD_MESSAGE : '供应商已保存')
  loadData()
  inventoryLoaded.value = false
  if (activeView.value === 'inventory') loadInventory(true)
  selectedId.value = row.id
}
function changed() { refreshToken.value++; loadData(); inventoryLoaded.value = false; if (activeView.value === 'inventory') loadInventory(true); notify('更新成功') }
function attachmentsUploaded(supplierId, complete) {
  if (complete && failedAttachmentSupplierId.value === supplierId) failedAttachmentSupplierId.value = null
}
function inventoryInfo(row) { const items = row.items || []; return { count: items.length, tight: items.filter(item => item.status === '紧张预警').length } }
watch(pageCount, count => { if (page.value > count) page.value = count })
watch(filters, () => { page.value = 1 }, { deep: true })
watch(employeeCode, changeIdentity, { immediate: true })
onBeforeUnmount(() => { controller.abort(); clearTimeout(toastTimer) })
</script>

<template>
  <div class="app-shell">
    <SidebarNav @open="navigate({ view: isAdmin(user) ? 'audit' : 'overview' })" />
    <div class="workspace">
      <header class="topbar">
        <nav class="breadcrumbs" aria-label="面包屑"><span>供应商管理</span><span class="breadcrumb-separator" aria-hidden="true">/</span><span class="current-crumb" aria-current="page">{{ viewName }}</span></nav>
        <div class="header-right"><label class="account-menu" for="account-select"><span class="avatar" aria-hidden="true">{{ accountName(user).slice(0, 1) }}</span><select id="account-select" v-model="employeeCode" aria-label="账号菜单"><option v-for="[code, label] in DEMO_ACCOUNT_CHOICES" :key="code" :value="code">{{ user?.employee_code === code ? accountLabel(user) : label }}</option></select></label></div>
      </header>
      <main class="main-content">
        <h1 class="visually-hidden">{{ viewName }}</h1>
        <nav v-if="visibleViews" class="workspace-tabs" aria-label="供应商工作区">
          <button v-for="[view, name] in visibleViews" :key="view" type="button"
            :aria-current="activeView === view ? 'page' : undefined" @click="navigate({ view })">{{ name }}</button>
        </nav>
        <div v-if="loadingUser" class="loading-line" aria-live="polite">加载中…</div>
        <div v-if="error" class="error-banner" role="alert"><Icon name="alert" :size="18" /><span>{{ error }}</span><button class="btn btn-ghost" @click="changeIdentity">重试</button></div>
        <template v-if="activeView === 'overview' && user && !isAdmin(user)">
          <div class="view-heading"><h2>供应总览</h2><button class="btn btn-outline" :disabled="loading" @click="loadData"><Icon name="refresh" :size="14" />刷新</button></div>
          <section class="kpi-grid overview-metrics" :class="{ 'four-cards': !canManage }" aria-label="供应商关键指标"><article v-for="card in overviewKpis" :key="card.label" :class="['kpi-card', { 'metric-clickable': card.target }]" :role="card.target ? 'button' : undefined" :tabindex="card.target ? 0 : undefined" :aria-label="card.target ? `查看${card.label}` : undefined" @click="card.target && navigate(card.target)" @keydown.enter.prevent="card.target && navigate(card.target)" @keydown.space.prevent="card.target && navigate(card.target)"><div class="kpi-top">{{ card.label }}</div><div :class="['kpi-value', { 'metric-warning': card.warning && Number(card.value) > 0 }]"><span>{{ card.value }}</span><small>{{ card.unit }}</small></div></article></section>
          <DashboardCharts v-if="canManage" :key="employeeCode" :summary="summary" :loading="loading" @navigate-stage="stage => navigate({ view: 'suppliers', stage })" @navigate-type="supplier_type => navigate({ view: 'suppliers', supplier_type })" @navigate-grade="grade => navigate({ view: 'suppliers', grade })" />
        </template>
        <section v-if="user && !isAdmin(user) && (activeView === 'overview' || activeView === 'alerts')" class="overview-alerts" aria-label="待处理事项"><article v-for="group in alertGroups" :key="group.title" class="panel alert-panel"><header class="panel-header"><h2>{{ group.title }} <span class="alert-count">{{ group.count ?? '—' }}</span></h2><button class="btn btn-link" @click="navigate(group.target)">查看全部</button></header><ul v-if="group.rows.length" class="alert-list"><li v-for="row in group.rows" :key="row.id"><button @click="selectedId = group.kind === 'inventory' ? row.supplier_id : row.id"><strong>{{ row.supplier_name }}</strong><span v-if="group.kind === 'inventory'" class="alert-detail"><code>{{ row.sku_code }}</code><span class="signal-warning">库存 {{ row.available_stock }}</span></span><span v-else class="alert-detail"><span v-if="group.kind === 'qualification'" :class="row.qualification_status === 'expired' ? 'signal-danger' : 'signal-warning'">{{ row.qualification_status === 'expired' ? '已过期' : '临期' }}</span><time>{{ formatDate(group.kind === 'qualification' ? row.qualification_expire_at : row.next_followup_at) }}</time></span></button></li></ul><div v-else class="empty-state">{{ loading ? '加载中…' : alerts ? '暂无预警' : '数据未加载' }}</div></article></section>
        <template v-if="activeView === 'suppliers' && user && !isAdmin(user)">
          <section class="kpi-grid four-cards directory-metrics" aria-label="名录核心指标"><article v-for="card in directoryKpis" :key="card.label" class="kpi-card"><div class="kpi-top">{{ card.label }}</div><div :class="['kpi-value', { 'metric-warning': card.warning && card.value > 0 }]"><span>{{ card.value }}</span><small>{{ card.unit }}</small></div></article></section>
          <section class="panel supplier-panel">
            <div class="supplier-panel-heading"><div class="title-inline"><h2>供应商名录</h2><span class="count-badge">{{ total }}</span></div><div class="toolbar-actions"><button v-if="canManage" class="btn btn-outline" :disabled="exporting || loadingUser" @click="exportCsv"><Icon name="export" :size="16" />{{ exporting ? '导出中' : '导出' }}</button><button v-if="canCreate(user)" class="btn btn-primary" @click="formState = { supplier: null }"><Icon name="plus" :size="16" />新建</button></div></div>
            <form class="filters directory-filters" aria-label="名录筛选" @submit.prevent>
              <div class="search-field"><Icon name="search" :size="16" /><input v-model="filters.keyword" type="search" placeholder="搜索供应商名称、编码" aria-label="搜索供应商" /></div>
              <select v-model="filters.supplier_type" aria-label="供应类别" @change="filters.sub_category = ''"><option value="">全部类别</option><option v-for="type in TYPES" :key="type">{{ type }}</option></select>
              <select v-if="!filters.supplier_type || filters.supplier_type === '服务外包'" v-model="filters.sub_category" aria-label="二级分类"><option value="">全部二级分类</option><option v-for="category in subCategories" :key="category">{{ category }}</option></select>
              <select v-model="filters.stage" aria-label="合作阶段"><option value="">全部阶段</option><option v-for="stage in STAGES" :key="stage">{{ stage }}</option></select>
              <select v-model="filters.grade" aria-label="供应商等级"><option value="">全部等级</option><option v-for="grade in GRADES" :key="grade">{{ grade }}</option></select>
              <select v-if="showOwnerOptions" v-model="filters.owner_id" aria-label="采购负责人"><option value="">全部负责人</option><option v-for="owner in ownerOptions" :key="owner.id" :value="owner.id">{{ personName(users, owner.id) }}</option></select>
              <select v-model="filters.qualification_status" aria-label="资质状态"><option value="">全部资质</option><option value="alert">资质预警</option><option value="expiring">即将到期</option><option value="expired">已过期</option><option value="valid">有效</option><option value="missing">待完善</option></select>
              <label class="support-filter"><input v-model="filters.overdue" type="checkbox" />逾期跟进</label>
              <label class="support-filter"><input v-model="filters.low_stock" type="checkbox" />低库存预警</label>
              <label v-if="showInternalFilters" class="support-filter"><input v-model="filters.need_support" type="checkbox" aria-label="需支持" />需支持</label>
              <button class="btn btn-outline" type="button" @click="resetFilters"><Icon name="refresh" :size="15" />重置</button>
            </form>
            <div class="table-wrap" :aria-busy="loading">
              <table class="data-table supplier-table">
                <thead><tr>
                  <th>供应商</th><th class="type-col">类别</th><th class="grade-col">等级</th><th class="stage-col">阶段</th>
                  <th v-if="showInternalFilters" class="owner-col">负责人</th><th class="stock-col align-right">供货目录</th>
                  <th class="qualification-col">资质状态</th><th class="followup-col">跟进计划</th><th class="actions-col align-right">操作</th>
                </tr></thead>
                <tbody><tr v-for="row in suppliers" :key="row.id"><td><button class="supplier-name-button" @click="selectedId = row.id"><span class="supplier-name-text"><strong :title="row.supplier_name">{{ row.supplier_name }}</strong><small class="mono">{{ row.supplier_code }}</small></span></button></td><td class="nowrap">{{ row.supplier_type }}<small v-if="row.sub_category" class="supplier-category-detail" :title="row.sub_category">{{ row.sub_category }}</small></td><td><span class="grade-label">{{ row.grade }}</span></td><td><span :class="['badge', badgeClass(row.stage)]"><span class="badge-dot"></span>{{ row.stage }}</span></td><td v-if="showInternalFilters"><span class="owner-cell">{{ personName(users, row.owner_id) }}</span></td><td class="align-right"><div class="stock-cell"><strong>{{ inventoryInfo(row).count }} <small>项{{ catalogLabels(row.supplier_type).entity }}</small></strong><span v-if="inventoryInfo(row).tight" class="stock-warning">{{ inventoryInfo(row).tight }} 项紧张</span><span v-else class="muted-text">供货正常</span></div></td><td><div :class="['qualification-cell', { expired: row.qualification_status === 'expired', expiring: row.qualification_status === 'expiring' }]"><span class="tiny-dot" :class="row.qualification_status === 'expired' ? 'red' : row.qualification_status === 'expiring' ? 'amber' : 'neutral'"></span>{{ ({ expired: '已过期', expiring: '即将到期', valid: '有效', missing: '待完善' })[row.qualification_status] }}<small class="numeric">{{ formatDate(row.qualification_expire_at) }}</small></div></td><td><div v-if="row.next_followup_at" :class="['followup-cell', { overdue: row.followup_overdue }]"><span class="numeric">{{ formatDate(row.next_followup_at) }}</span><small v-if="row.followup_overdue">逾期跟进</small><small v-else>计划跟进</small></div><span v-else class="muted-text">—</span></td><td class="align-right"><div class="row-actions"><button class="btn btn-link" @click="selectedId = row.id">详情</button><button v-if="canEdit(user, row)" class="btn btn-link secondary-link" @click="formState = { supplier: row }">编辑</button></div></td></tr></tbody>
              </table>
              <div v-if="!suppliers.length" class="empty-state"><Icon :name="error ? 'alert' : 'box'" :size="32" /><strong>{{ loading ? '正在加载' : error ? '暂时无法加载' : '暂无匹配供应商' }}</strong><p>{{ loading ? '请稍候' : error ? '请检查服务连接后重试' : hasFilters ? '请调整筛选条件' : '当前范围暂无供应商' }}</p></div>
            </div>
            <div class="pagination"><span>共 <strong>{{ total }}</strong> 家供应商<span class="pagination-sep">·</span>每页<select v-model.number="pageSize" aria-label="每页条数" @change="changePage(1)"><option :value="10">10 条</option><option :value="20">20 条</option><option :value="50">50 条</option></select></span><div class="page-controls"><button class="page-arrow" :disabled="page <= 1 || loading" aria-label="上一页" @click="changePage(page - 1)"><Icon name="chevron" :size="16" class="rotate-180" /></button><button v-for="number in pageCount" :key="number" :class="['page-number', { active: page === number }]" :disabled="loading" :aria-label="`第 ${number} 页`" @click="changePage(number)">{{ number }}</button><button class="page-arrow" :disabled="page >= pageCount || loading" aria-label="下一页" @click="changePage(page + 1)"><Icon name="chevron" :size="16" /></button></div></div>
          </section>
        </template>
        <InventoryLedger v-if="activeView === 'inventory' && user && !isAdmin(user)" :key="employeeCode" :user="user" :api="api" :items="inventoryRows" :loading="inventoryLoading" :error="inventoryError" v-model:keyword="inventoryKeyword" v-model:low-stock="inventoryLowStock" @open-supplier="id => { selectedId = id }" @retry="refreshInventory" />
        <AuditLog v-if="activeView === 'audit' && canAudit(user)" :key="employeeCode" :api="api" :user="user" :users="users" :refresh-token="refreshToken" />
      </main>
    </div>
    <SupplierDrawer v-if="selectedId && user" :key="`${employeeCode}-${selectedId}`" :supplier-id="selectedId" :user="user" :users="users" :api="api" :attachment-failed="failedAttachmentSupplierId === selectedId" :refresh-token="refreshToken" @close="selectedId = null" @edit="row => { formState = { supplier: row } }" @changed="changed" @attachments-uploaded="attachmentsUploaded" />
    <SupplierForm v-if="formState && user" :key="employeeCode" :supplier="formState.supplier" :user="user" :users="users" :api="api" @close="formState = null" @saved="saved" />
    <Transition name="toast"><div v-if="toast" class="toast-message" role="status"><Icon name="check" :size="18" />{{ toast }}</div></Transition>
  </div>
</template>
