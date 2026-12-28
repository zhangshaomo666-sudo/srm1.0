<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import Icon from './components/Icon.vue'
import SidebarNav from './components/SidebarNav.vue'
import InventoryLedger from './components/InventoryLedger.vue'
import CatalogFilters from './components/CatalogFilters.vue'
import MultiSelect from './components/MultiSelect.vue'
import DashboardCharts from './components/DashboardCharts.vue'
import AuditLog from './components/AuditLog.vue'
import SupplierForm from './components/SupplierForm.vue'
import SupplierDrawer from './components/SupplierDrawer.vue'
import { createApi, isAbort } from './lib/api.js'
import { emptyCatalogFilters, fetchAllPages, filterSuppliers } from './lib/collections.js'
import { PARTIAL_UPLOAD_MESSAGE } from './lib/attachments.js'
import { catalogLabels } from './lib/catalogLabels.js'
import { GRADES, POOLS, poolOfStage, QUALIFICATIONS, SERVICE_SUB_CATEGORIES, DEMO_ACCOUNT_CHOICES,
  canSummary, canAudit, canCreate, isCatalog, isAdmin, isLeadership,
  canEdit, badgeClass, formatDate, formatMoney, personName, accountName, accountLabel, sortStaff } from './lib/domain.js'

const employeeCode = ref('EMP003')
const users = ref([])
const user = computed(() => users.value.find(item => item.employee_code === employeeCode.value))
const activeView = ref('overview')
const lastPool = ref('admission')
const emptyFilters = () => ({
  ...emptyCatalogFilters(), keyword: '', grade: [], overdue: false, need_support: false,
})
const filters = reactive(emptyFilters())
const appliedFilters = computed(() => queryFilters())
const page = ref(1)
const pageSize = ref(20)
const allSuppliers = ref([])
const supplierTotal = ref(null)
const summary = ref(null)
const inventoryRows = ref([])
const inventoryLoaded = ref(false)
const inventoryLoading = ref(false)
const inventoryError = ref('')
const inventoryKeyword = ref('')
const inventoryFilters = reactive(emptyCatalogFilters())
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

const canManage = computed(() => isLeadership(user.value))
const showInternalFilters = computed(() => user.value && !isCatalog(user.value))
const currentPool = computed(() => POOLS[activeView.value])
const filteredSuppliers = computed(() => filterSuppliers(allSuppliers.value.filter(row =>
  currentPool.value?.stages.includes(row.stage)), appliedFilters.value))
const total = computed(() => filteredSuppliers.value.length)
const suppliers = computed(() => filteredSuppliers.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const hasFilters = computed(() => Object.keys(appliedFilters.value).some(key => key !== 'pool'))
const ownerOptions = computed(() => showInternalFilters.value ? users.value.filter(canCreate) : [])
const workspaceViews = { directory: '供应商名录', inventory: '供货与库存台账', overview: '供应商总览', audit: '审计日志' }
const primaryView = computed(() => currentPool.value ? 'directory' : activeView.value)
const primaryTabs = computed(() => Object.entries(workspaceViews).filter(([view]) =>
  view !== 'audit' || canAudit(user.value)))
const poolTabs = computed(() => Object.entries(POOLS).filter(([view]) => view !== 'admission' || !isAdmin(user.value)))
const viewName = computed(() => currentPool.value?.label || workspaceViews[activeView.value])

function availablePool(preferred) {
  return poolTabs.value.some(([view]) => view === preferred) ? preferred : poolTabs.value[0][0]
}
const subCategories = computed(() => [...new Set([
  ...SERVICE_SUB_CATEGORIES, ...allSuppliers.value.map(row => row.sub_category).filter(Boolean),
])])
const qualificationLabels = Object.fromEntries(QUALIFICATIONS.map(({ value, label }) => [value, label]))
const chartSummary = computed(() => {
  if (summary.value) return summary.value
  const rows = allSuppliers.value
  const grouped = field => rows.reduce((result, row) => {
    result[row[field]] = (result[row[field]] || 0) + 1
    return result
  }, {})
  return { total: rows.length, by_stage: grouped('stage'), by_type: grouped('supplier_type'), by_grade: grouped('grade') }
})
const overviewKpis = computed(() => {
  const rows = allSuppliers.value
  return [
    { label: '供应商', value: supplierTotal.value ?? '—', unit: '家' },
    { label: '合格准入', value: rows.filter(row => row.stage === '合格准入').length, unit: '家', target: { view: 'qualified' } },
    { label: 'A级占比', value: rows.length ? Math.round(rows.filter(row => row.grade === 'A级核心').length * 100 / rows.length) : 0, unit: '%' },
    ...(summary.value ? [{ label: '预估年采额', value: formatMoney(summary.value.estimated_annual_amount), unit: '万元', amount: true }] : []),
    { label: '临期及过期', value: rows.filter(row => ['expiring', 'expired'].includes(row.qualification_status)).length, unit: '家', warning: true },
    { label: '库存紧张', value: rows.reduce((total, row) => total + inventoryInfo(row).tight, 0), unit: '项', warning: true,
      target: { view: 'inventory', item_status: ['紧张预警'] } },
  ]
})
const directoryKpis = computed(() => [
  { label: '供应商', value: total.value, unit: '家' },
  { label: '临期及过期', value: filteredSuppliers.value.filter(row => ['expired', 'expiring'].includes(row.qualification_status)).length, unit: '家', warning: true },
  { label: '逾期跟进', value: filteredSuppliers.value.filter(row => row.followup_overdue).length, unit: '家', warning: true },
  { label: '目录条目', value: filteredSuppliers.value.reduce((count, row) => count + inventoryInfo(row).count, 0), unit: '项' },
])

function notify(message) { toast.value = message; clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.value = '' }, 4000) }
function queryFilters() {
  const values = { ...filters, keyword: filters.keyword.trim(), pool: currentPool.value ? activeView.value : null }
  if (!showInternalFilters.value) delete values.owner_id
  if (!showInternalFilters.value) delete values.need_support
  return Object.fromEntries(Object.entries(values).filter(([, value]) => Array.isArray(value) ? value.length : Boolean(value)))
}
async function loadData() {
  if (!user.value) return
  const version = ++requestVersion; const identity = identityVersion; const currentApi = api.value
  loading.value = true; error.value = ''
  const queries = [fetchAllPages(currentApi, '/suppliers')]
  if (canSummary(user.value)) queries.push(currentApi.get('/suppliers/summary'))
  const results = await Promise.allSettled(queries)
  if (version !== requestVersion || identity !== identityVersion) return
  if (results[0].status === 'fulfilled') { allSuppliers.value = results[0].value.items; supplierTotal.value = results[0].value.total }
  else if (!isAbort(results[0].reason)) { allSuppliers.value = []; supplierTotal.value = null; error.value = results[0].reason.message || '连接失败，请稍后重试' }
  summary.value = results[1]?.status === 'fulfilled' ? results[1].value : null
  const extraError = results.slice(1).find(result => result.status === 'rejected' && !isAbort(result.reason))
  if (extraError && !error.value) error.value = `部分数据未加载：${extraError.reason.message}`
  loading.value = false
}
async function loadInventory(force = false) {
  if (!user.value || (inventoryLoaded.value && !force)) return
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
  allSuppliers.value = []; summary.value = null; supplierTotal.value = null
  inventoryRows.value = []; inventoryLoaded.value = false; inventoryError.value = ''; inventoryLoading.value = false
  inventoryKeyword.value = ''; Object.assign(inventoryFilters, emptyCatalogFilters())
  selectedId.value = null; formState.value = null; error.value = ''; toast.value = ''; exporting.value = false
  failedAttachmentSupplierId.value = null; resetFilters(); loading.value = false; loadingUser.value = true
  try {
    const directory = await api.value.get('/users')
    if (version !== identityVersion) return
    users.value = sortStaff(directory)
    if (!user.value) throw new Error('账号不可用，请重新选择')
    if (currentPool.value) {
      activeView.value = availablePool(activeView.value)
      lastPool.value = activeView.value
    } else if (activeView.value === 'audit' && !canAudit(user.value)) {
      activeView.value = 'overview'
    }
    await Promise.all([loadData(), activeView.value === 'inventory' ? loadInventory() : Promise.resolve()])
  } catch (cause) { if (!isAbort(cause) && version === identityVersion) error.value = cause.message || '连接失败，请稍后重试' }
  finally { if (version === identityVersion) loadingUser.value = false }
}
function resetFilters() { Object.assign(filters, emptyFilters()); page.value = 1 }
function changePage(next) { page.value = next }
function navigate({ view: targetView, ...conditions }) {
  if (!user.value) return
  const view = targetView === 'directory' ? availablePool(lastPool.value) : targetView
  const allowed = POOLS[view] ? poolTabs.value : primaryTabs.value
  if (!allowed.some(([key]) => key === view)) return
  selectedId.value = null; formState.value = null
  if (view !== activeView.value || Object.keys(conditions).length) resetFilters()
  activeView.value = view
  if (POOLS[view]) {
    lastPool.value = view
    Object.assign(filters, conditions)
  }
  if (view === 'inventory') {
    if (conditions.item_status) { Object.assign(inventoryFilters, emptyCatalogFilters(), conditions); inventoryKeyword.value = '' }
    loadInventory()
  }
}
function openChartFilter(conditions) {
  const view = conditions.stage ? poolOfStage(conditions.stage[0]) : isAdmin(user.value) ? 'qualified' : 'admission'
  navigate({ view, ...conditions })
}
function moveToSupplierPool(stage) {
  const pool = poolOfStage(stage)
  if (pool && pool !== activeView.value) {
    resetFilters()
    activeView.value = pool
    lastPool.value = pool
  }
}
async function exportCsv() {
  if (!canManage.value || exporting.value) return
  const identity = identityVersion; exporting.value = true
  try {
    const blob = await api.value.export(appliedFilters.value)
    if (identity !== identityVersion) return
    const url = URL.createObjectURL(blob); const anchor = document.createElement('a')
    anchor.href = url; anchor.download = `供应商名录-${new Date().toISOString().slice(0, 10)}.csv`; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); notify('导出成功')
  } catch (cause) { if (!isAbort(cause) && identity === identityVersion) notify(cause.message || '导出失败') }
  finally { if (identity === identityVersion) exporting.value = false }
}
function saved(row, failedAttachments) {
  if (formState.value?.supplier?.stage !== row.stage) moveToSupplierPool(row.stage)
  formState.value = null
  refreshToken.value++
  failedAttachmentSupplierId.value = failedAttachments ? row.id : null
  notify(failedAttachments ? PARTIAL_UPLOAD_MESSAGE : '供应商已保存')
  loadData()
  inventoryLoaded.value = false
  if (activeView.value === 'inventory') loadInventory(true)
  selectedId.value = row.id
}
function changed(stage) { if (stage) moveToSupplierPool(stage); refreshToken.value++; loadData(); inventoryLoaded.value = false; if (activeView.value === 'inventory') loadInventory(true); notify('更新成功') }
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
    <SidebarNav @open="navigate({ view: 'overview' })" />
    <div class="workspace">
      <header class="topbar">
        <nav class="breadcrumbs" aria-label="面包屑">
          <span>供应商管理</span><span class="breadcrumb-separator" aria-hidden="true">/</span>
          <template v-if="currentPool"><span>供应商名录</span><span class="breadcrumb-separator" aria-hidden="true">/</span></template>
          <span class="current-crumb" aria-current="page">{{ viewName }}</span>
        </nav>
        <div class="header-right"><label class="account-menu" for="account-select"><span class="avatar" aria-hidden="true">{{ accountName(user).slice(0, 1) }}</span><select id="account-select" v-model="employeeCode" aria-label="账号菜单"><option v-for="person in DEMO_ACCOUNT_CHOICES" :key="person.employee_code" :value="person.employee_code">{{ accountLabel(person) }}</option></select></label></div>
      </header>
      <main class="main-content">
        <h1 class="visually-hidden">{{ viewName }}</h1>
        <div v-if="user" class="workspace-navigation">
          <nav class="workspace-tabs" aria-label="供应商工作区">
            <button v-for="[view, name] in primaryTabs" :key="view" type="button"
              :aria-current="primaryView === view ? 'page' : undefined" @click="navigate({ view })">{{ name }}</button>
          </nav>
          <nav v-if="currentPool" class="workspace-tabs" aria-label="供应商板块">
            <button v-for="[view, pool] in poolTabs" :key="view" type="button"
              :aria-current="activeView === view ? 'page' : undefined" @click="navigate({ view })">{{ pool.label }}</button>
          </nav>
        </div>
        <div v-if="loadingUser" class="loading-line" aria-live="polite">加载中…</div>
        <div v-if="error" class="error-banner" role="alert"><Icon name="alert" :size="18" /><span>{{ error }}</span><button class="btn btn-ghost" @click="changeIdentity">重试</button></div>
        <template v-if="activeView === 'overview' && user">
          <div class="view-heading"><h2>供应商总览</h2><button class="btn btn-outline" :disabled="loading" @click="loadData"><Icon name="refresh" :size="14" />刷新</button></div>
          <section class="kpi-grid overview-metrics" :class="{ 'has-amount': summary }" aria-label="供应商关键指标"><article v-for="card in overviewKpis" :key="card.label" :class="['kpi-card', { 'metric-clickable': card.target, 'amount-card': card.amount }]" :role="card.target ? 'button' : undefined" :tabindex="card.target ? 0 : undefined" :aria-label="card.target ? `查看${card.label}` : undefined" @click="card.target && navigate(card.target)" @keydown.enter.prevent="card.target && navigate(card.target)" @keydown.space.prevent="card.target && navigate(card.target)"><div class="kpi-top">{{ card.label }}</div><div :class="['kpi-value', { 'metric-warning': card.warning && Number(card.value) > 0 }]"><span>{{ card.value }}</span><small>{{ card.unit }}</small></div></article></section>
          <DashboardCharts :key="employeeCode" :summary="chartSummary" :loading="loading"
            @navigate-stage="stage => openChartFilter({ stage: [stage] })"
            @navigate-type="supplier_type => openChartFilter({ supplier_type: [supplier_type] })"
            @navigate-grade="grade => openChartFilter({ grade: [grade] })" />
        </template>
        <template v-if="currentPool && user">
          <section class="kpi-grid four-cards directory-metrics" aria-label="名录核心指标"><article v-for="card in directoryKpis" :key="card.label" class="kpi-card"><div class="kpi-top">{{ card.label }}</div><div :class="['kpi-value', { 'metric-warning': card.warning && card.value > 0 }]"><span>{{ card.value }}</span><small>{{ card.unit }}</small></div></article></section>
          <section class="panel supplier-panel">
            <div class="supplier-panel-heading"><div class="title-inline"><h2>{{ currentPool.label }}</h2><span class="count-badge">{{ total }}</span></div><div class="toolbar-actions"><button v-if="canManage" class="btn btn-outline" :disabled="exporting || loadingUser" @click="exportCsv"><Icon name="export" :size="16" />{{ exporting ? '导出中' : '导出' }}</button><button v-if="canCreate(user)" class="btn btn-primary" @click="formState = { supplier: null }"><Icon name="plus" :size="16" />新建</button></div></div>
            <form class="filters directory-filters" aria-label="名录筛选" @submit.prevent>
              <div class="search-field"><Icon name="search" :size="16" /><input v-model="filters.keyword" type="search" placeholder="搜索供应商名称、编码" aria-label="搜索供应商" /></div>
              <CatalogFilters :filters="filters" :sub-categories="subCategories" :owners="ownerOptions" :stages="currentPool.stages" />
              <MultiSelect v-model="filters.grade" label="供应商等级" placeholder="全部等级" :options="GRADES.map(grade => ({ value: grade, label: grade }))" />
              <label class="support-filter"><input v-model="filters.overdue" type="checkbox" />逾期跟进</label>
              <label v-if="showInternalFilters" class="support-filter"><input v-model="filters.need_support" type="checkbox" aria-label="需支持" />需支持</label>
              <button class="btn btn-outline" type="button" @click="resetFilters"><Icon name="refresh" :size="15" />重置</button>
            </form>
            <div class="table-wrap" :aria-busy="loading">
              <table class="data-table supplier-table">
                <thead><tr>
                  <th>供应商</th><th class="type-col">类别</th><th class="grade-col">等级</th><th class="stage-col">阶段</th>
                  <th v-if="showInternalFilters" class="owner-col">负责人</th><th class="stock-col align-right">供货目录</th>
                  <th class="qualification-col">资质状态</th><th class="followup-col">最近跟进</th><th class="actions-col align-right">操作</th>
                </tr></thead>
                <tbody><tr v-for="row in suppliers" :key="row.id"><td><button class="supplier-name-button" @click="selectedId = row.id"><span class="supplier-name-text"><strong :title="row.supplier_name">{{ row.supplier_name }}</strong><small class="mono">{{ row.supplier_code }}</small></span></button></td><td class="nowrap">{{ row.supplier_type }}<small v-if="row.sub_category" class="supplier-category-detail" :title="row.sub_category">{{ row.sub_category }}</small></td><td><span class="grade-label">{{ row.grade }}</span></td><td><span :class="['badge', badgeClass(row.stage)]"><span class="badge-dot"></span>{{ row.stage }}</span></td><td v-if="showInternalFilters"><span class="owner-cell">{{ personName(users, row.owner_id) }}</span></td><td class="align-right"><div class="stock-cell"><strong>{{ inventoryInfo(row).count }} <small>项{{ catalogLabels(row.supplier_type).entity }}</small></strong><span v-if="inventoryInfo(row).tight" class="stock-warning">{{ inventoryInfo(row).tight }} 项紧张</span><span v-else class="muted-text">供货正常</span></div></td><td><div :class="['qualification-cell', { expired: row.qualification_status === 'expired', expiring: row.qualification_status === 'expiring' }]"><span class="tiny-dot" :class="row.qualification_status === 'expired' ? 'red' : row.qualification_status === 'expiring' ? 'amber' : 'neutral'"></span>{{ qualificationLabels[row.qualification_status] }}<small class="numeric">{{ formatDate(row.qualification_expire_at) }}</small></div></td><td><div v-if="row.last_followup_at || row.created_at" :class="['followup-cell', { overdue: row.followup_overdue }]"><span class="numeric">{{ formatDate(row.last_followup_at || row.created_at) }}</span><small v-if="row.followup_overdue">逾期跟进</small><small v-else>{{ row.last_followup_at ? '跟进' : '建档' }}</small></div><span v-else class="muted-text">—</span></td><td class="align-right"><div class="row-actions"><button class="btn btn-link" @click="selectedId = row.id">详情</button><button v-if="canEdit(user, row)" class="btn btn-link secondary-link" @click="formState = { supplier: row }">编辑</button></div></td></tr></tbody>
              </table>
              <div v-if="!suppliers.length" class="empty-state"><Icon :name="error ? 'alert' : 'box'" :size="32" /><strong>{{ loading ? '正在加载' : error ? '暂时无法加载' : '暂无匹配供应商' }}</strong><p>{{ loading ? '请稍候' : error ? '请检查服务连接后重试' : hasFilters ? '请调整筛选条件' : '当前范围暂无供应商' }}</p></div>
            </div>
            <div class="pagination"><span>共 <strong>{{ total }}</strong> 家供应商<span class="pagination-sep">·</span>每页<select v-model.number="pageSize" aria-label="每页条数" @change="changePage(1)"><option :value="10">10 条</option><option :value="20">20 条</option><option :value="50">50 条</option></select></span><div class="page-controls"><button class="page-arrow" :disabled="page <= 1 || loading" aria-label="上一页" @click="changePage(page - 1)"><Icon name="chevron" :size="16" class="rotate-180" /></button><button v-for="number in pageCount" :key="number" :class="['page-number', { active: page === number }]" :disabled="loading" :aria-label="`第 ${number} 页`" @click="changePage(number)">{{ number }}</button><button class="page-arrow" :disabled="page >= pageCount || loading" aria-label="下一页" @click="changePage(page + 1)"><Icon name="chevron" :size="16" /></button></div></div>
          </section>
        </template>
        <InventoryLedger v-if="activeView === 'inventory' && user" :key="employeeCode" :user="user" :api="api" :items="inventoryRows" :loading="inventoryLoading" :error="inventoryError" v-model:keyword="inventoryKeyword" :filters="inventoryFilters" :sub-categories="subCategories" :owners="ownerOptions" @open-supplier="id => { selectedId = id }" @retry="refreshInventory" />
        <AuditLog v-if="activeView === 'audit' && canAudit(user)" :key="employeeCode" :api="api" :user="user" :users="users" :refresh-token="refreshToken" />
      </main>
    </div>
    <SupplierDrawer v-if="selectedId && user" :key="`${employeeCode}-${selectedId}`" :supplier-id="selectedId" :user="user" :users="users" :api="api" :attachment-failed="failedAttachmentSupplierId === selectedId" :refresh-token="refreshToken" @close="selectedId = null" @edit="row => { formState = { supplier: row } }" @changed="changed" @attachments-uploaded="attachmentsUploaded" />
    <SupplierForm v-if="formState && user" :key="employeeCode" :supplier="formState.supplier" :user="user" :users="users" :api="api" @close="formState = null" @saved="saved" />
    <Transition name="toast"><div v-if="toast" class="toast-message" role="status"><Icon name="check" :size="18" />{{ toast }}</div></Transition>
  </div>
</template>
