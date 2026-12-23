<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import Icon from './components/Icon.vue'
import DashboardCharts from './components/DashboardCharts.vue'
import AuditLog from './components/AuditLog.vue'
import SupplierForm from './components/SupplierForm.vue'
import SupplierDrawer from './components/SupplierDrawer.vue'
import { createApi, isAbort } from './lib/api.js'
import { TYPES, GRADES, STAGES, canSummary, canAudit, canCreate, isCatalog, isAdmin,
  canEdit, badgeClass, formatDate, formatMoney, personName, accountName, accountLabel } from './lib/domain.js'

const employeeCode = ref('EMP003')
const users = ref([])
const user = computed(() => users.value.find(item => item.employee_code === employeeCode.value))
const activeView = ref('suppliers')
const filters = reactive({ keyword: '', supplier_type: '', stage: '', grade: '', owner_id: '', overdue: false, qualification_status: '', need_support: false })
const appliedFilters = ref({})
const page = ref(1)
const pageSize = ref(10)
const suppliers = ref([])
const total = ref(0)
const summary = ref(null)
const alerts = ref(null)
const loading = ref(false)
const loadingUser = ref(false)
const error = ref('')
const toast = ref('')
const selectedId = ref(null)
const formState = ref(null)
const refreshToken = ref(0)
const exporting = ref(false)
let toastTimer
let controller = new AbortController()
const api = ref(createApi(employeeCode.value, controller.signal))
let identityVersion = 0
let requestVersion = 0

const canManage = computed(() => canSummary(user.value))
const showInternalFilters = computed(() => user.value && !isCatalog(user.value))
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const hasFilters = computed(() => Object.values(appliedFilters.value).some(Boolean))
const ownerOptions = computed(() => users.value.filter(item => ['buyer', 'department_manager'].includes(item.role)
  && (user.value?.role !== 'department_manager' || item.department_id === user.value.department_id)))
const titleDate = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' }).format(new Date())
const kpis = computed(() => {
  if (summary.value && canManage.value) return [
    { label: '供应商', value: summary.value.total, unit: '家', icon: 'box', color: 'green' },
    { label: '合格准入', value: summary.value.qualified_count, unit: '家', icon: 'shield', color: 'blue' },
    { label: 'A级占比', value: Math.round(summary.value.a_grade_ratio * 100), unit: '%', icon: 'layers', color: 'green' },
    { label: '预估年采额', value: formatMoney(summary.value.estimated_annual_amount), unit: '万元', icon: 'grid', color: 'blue' },
    { label: '资质预警', value: summary.value.qualification_expiring_count + summary.value.qualification_expired_count, unit: '家', icon: 'clock', color: 'amber' },
    { label: '库存紧张', value: summary.value.tight_inventory_count, unit: '项', icon: 'alert', color: 'amber' },
  ]
  return [
    { label: '供应商', value: total.value, unit: '家', icon: 'box', color: 'green' },
    { label: '逾期跟进', value: alerts.value?.overdue?.length ?? '—', unit: '家', icon: 'clock', color: 'amber' },
    { label: '资质预警', value: alerts.value ? alerts.value.qualification_expiring.length + alerts.value.qualification_expired.length : '—', unit: '家', icon: 'shield', color: 'amber' },
    { label: '库存紧张', value: alerts.value?.tight_inventory?.length ?? '—', unit: '项', icon: 'layers', color: 'blue' },
  ]
})

function notify(message) {
  toast.value = message
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = '' }, 4000)
}
function queryFilters() {
  const values = { ...filters, keyword: filters.keyword.trim() }
  if (!values.overdue) delete values.overdue
  if (!values.need_support) delete values.need_support
  if (!showInternalFilters.value) { delete values.owner_id; delete values.need_support }
  return Object.fromEntries(Object.entries(values).filter(([, value]) => value !== ''))
}
async function loadData() {
  if (!user.value || isAdmin(user.value)) return
  const version = ++requestVersion
  const identity = identityVersion
  loading.value = true
  error.value = ''
  const currentApi = api.value
  const queries = [
    currentApi.get('/suppliers', { ...appliedFilters.value, page: page.value, page_size: pageSize.value }),
    currentApi.get('/suppliers/alerts'),
  ]
  if (canManage.value) queries.push(currentApi.get('/suppliers/summary', appliedFilters.value))
  const results = await Promise.allSettled(queries)
  if (version !== requestVersion || identity !== identityVersion) return
  if (results[0].status === 'fulfilled') {
    suppliers.value = results[0].value.items
    total.value = results[0].value.total
    const lastPage = Math.max(1, Math.ceil(total.value / pageSize.value))
    if (page.value > lastPage) { page.value = lastPage; return loadData() }
  } else if (!isAbort(results[0].reason)) {
    suppliers.value = []
    total.value = 0
    error.value = results[0].reason.message || '连接失败，请稍后重试'
  }
  if (results[1].status === 'fulfilled') alerts.value = results[1].value
  else alerts.value = null
  if (canManage.value && results[2]?.status === 'fulfilled') summary.value = results[2].value
  else summary.value = null
  const extraError = results.slice(1).find(result => result.status === 'rejected' && !isAbort(result.reason))
  if (extraError && !error.value) error.value = `部分数据未加载：${extraError.reason.message}`
  loading.value = false
}
async function changeIdentity() {
  const version = ++identityVersion
  requestVersion++
  controller.abort()
  controller = new AbortController()
  api.value = createApi(employeeCode.value, controller.signal)
  suppliers.value = []; summary.value = null; alerts.value = null; total.value = 0
  selectedId.value = null; formState.value = null; error.value = ''; toast.value = ''
  resetFilters(false)
  loading.value = false
  loadingUser.value = true
  try {
    const directory = await api.value.get('/users')
    if (version !== identityVersion) return
    users.value = directory
    if (!user.value) throw new Error('账号不可用，请重新选择')
    if (isAdmin(user.value)) activeView.value = 'audit'
    else if (activeView.value === 'audit' && !canAudit(user.value)) activeView.value = 'suppliers'
    await loadData()
  } catch (err) { if (!isAbort(err) && version === identityVersion) error.value = err.message || '连接失败，请稍后重试' }
  finally { if (version === identityVersion) loadingUser.value = false }
}
function resetFilters(load = true) {
  Object.assign(filters, { keyword: '', supplier_type: '', stage: '', grade: '', owner_id: '', overdue: false, qualification_status: '', need_support: false })
  appliedFilters.value = {}; page.value = 1
  if (load) loadData()
}
function applyFilters() { page.value = 1; appliedFilters.value = queryFilters(); loadData() }
function setType(type) { filters.supplier_type = type; applyFilters() }
function quickFilter(name) {
  if (name === 'qualification_status') filters.qualification_status = filters.qualification_status === 'expiring' ? '' : 'expiring'
  else filters[name] = !filters[name]
  applyFilters()
}
function changePage(next) { page.value = next; loadData() }
async function exportCsv() {
  const identity = identityVersion
  exporting.value = true
  try {
    const blob = await api.value.export(appliedFilters.value)
    if (identity !== identityVersion) return
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url; anchor.download = `供应商名录-${new Date().toISOString().slice(0, 10)}.csv`
    anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
    notify('导出成功')
  } catch (err) { if (!isAbort(err) && identity === identityVersion) notify(err.message || '导出失败') }
  finally { exporting.value = false }
}
function saved(row) { formState.value = null; refreshToken.value++; notify('供应商已保存'); loadData(); selectedId.value = row.id }
function changed() { refreshToken.value++; loadData(); notify('更新成功') }
function inventoryInfo(row) {
  const items = row.items || []
  return { count: items.length, stock: items.reduce((sum, item) => sum + Number(item.available_stock || 0), 0), tight: items.filter(item => item.status === '紧张预警').length }
}
watch(employeeCode, changeIdentity, { immediate: true })
onBeforeUnmount(() => { controller.abort(); clearTimeout(toastTimer) })
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar">
      <a class="brand" href="#" aria-label="供应商管理首页" @click.prevent="activeView = isAdmin(user) ? 'audit' : 'suppliers'">
        <span class="brand-mark"><Icon name="box" :size="25" /></span><span>供应商管理<span class="brand-sub">采购协同</span></span>
      </a>
      <div class="nav-caption">工作空间</div>
      <nav class="main-nav" aria-label="主导航">
        <button v-if="!isAdmin(user)" :class="['nav-item', { active: activeView === 'suppliers' }]" @click="activeView = 'suppliers'"><Icon name="grid" /><span>供应名录</span><span class="nav-dot" v-if="activeView === 'suppliers'"></span></button>
        <button v-if="canAudit(user)" :class="['nav-item', { active: activeView === 'audit' }]" @click="activeView = 'audit'"><Icon name="audit" /><span>审计日志</span><span class="nav-dot" v-if="activeView === 'audit'"></span></button>
      </nav>
    </aside>

    <div class="workspace">
      <header class="topbar">
        <div class="breadcrumb">工作空间<Icon name="chevron" :size="14" /><strong>{{ activeView === 'audit' ? '审计日志' : '供应商总览' }}</strong></div>
        <div class="header-right"><label class="account-menu" for="account-select"><span class="avatar" aria-hidden="true">{{ accountName(user).slice(0, 1) }}</span><select id="account-select" v-model="employeeCode" aria-label="账号菜单"><option v-if="!users.length" value="EMP003">加载中</option><option v-for="person in users" :key="person.id" :value="person.employee_code">{{ accountLabel(person) }}</option></select></label></div>
      </header>

      <main class="main-content">
        <div class="page-heading"><h1>{{ activeView === 'audit' ? '审计日志' : '供应商总览' }}</h1><span class="page-date">{{ titleDate }}</span></div>
        <div v-if="loadingUser" class="loading-line" aria-live="polite">加载中…</div>
        <div v-if="error" class="error-banner" role="alert"><Icon name="alert" :size="18" /><span>{{ error }}</span><button class="btn btn-ghost" @click="changeIdentity">重试</button></div>

        <template v-if="activeView === 'suppliers' && user && !isAdmin(user)">
          <section class="kpi-grid" :class="{ 'four-cards': !canManage }" aria-label="供应商关键指标">
            <article v-for="card in kpis" :key="card.label" class="kpi-card"><div class="kpi-top"><span>{{ card.label }}</span><span :class="['kpi-icon', card.color]"><Icon :name="card.icon" :size="18" /></span></div><div class="kpi-value"><span>{{ loading && !summary && card.value === 0 ? '—' : card.value }}</span><small>{{ card.unit }}</small></div></article>
          </section>
          <DashboardCharts v-if="canManage" :key="employeeCode" :summary="summary" :loading="loading" />

          <section class="panel supplier-panel">
            <div class="supplier-panel-heading"><div class="title-inline"><span class="section-marker"></span><h2>供应商名录</h2><span class="count-badge">{{ total }}</span></div><div class="toolbar-actions"><button v-if="canManage" class="btn btn-outline" :disabled="exporting || loadingUser" @click="exportCsv"><Icon name="export" :size="16" />{{ exporting ? '导出中' : '导出' }}</button><button v-if="canCreate(user)" class="btn btn-primary" @click="formState = { supplier: null }"><Icon name="plus" :size="16" />新建</button></div></div>
            <div class="category-tabs" role="tablist" aria-label="供应商类别"><button v-for="type in ['', ...TYPES]" :key="type" role="tab" :aria-selected="filters.supplier_type === type" :class="{ active: filters.supplier_type === type }" @click="setType(type)">{{ type || '全部类别' }}</button></div>
            <form class="filters" @submit.prevent="applyFilters"><div class="search-field"><Icon name="search" :size="17" /><input v-model="filters.keyword" placeholder="搜索供应商名称、编码" aria-label="搜索供应商" /></div><select v-model="filters.stage" aria-label="合作阶段"><option value="">全部阶段</option><option v-for="stage in STAGES" :key="stage">{{ stage }}</option></select><select v-model="filters.grade" aria-label="供应商等级"><option value="">全部等级</option><option v-for="grade in GRADES" :key="grade">{{ grade }}</option></select><select v-if="showInternalFilters" v-model="filters.owner_id" aria-label="采购负责人"><option value="">全部负责人</option><option v-for="owner in ownerOptions" :key="owner.id" :value="owner.id">{{ personName(users, owner.id) }}</option></select><button class="btn btn-primary" type="submit">查询</button><button class="btn btn-text" type="button" @click="resetFilters()"><Icon name="refresh" :size="15" />重置</button></form>
            <div class="quick-filter-bar"><span class="quick-label"><Icon name="filter" :size="14" />快捷筛选</span><button :class="['filter-chip', { selected: filters.overdue }]" :aria-pressed="filters.overdue" @click="quickFilter('overdue')"><span class="tiny-dot amber"></span>逾期跟进</button><button :class="['filter-chip', { selected: filters.qualification_status === 'expiring' }]" :aria-pressed="filters.qualification_status === 'expiring'" @click="quickFilter('qualification_status')"><span class="tiny-dot amber"></span>资质临期</button><button v-if="showInternalFilters" :class="['filter-chip', { selected: filters.need_support }]" :aria-pressed="filters.need_support" @click="quickFilter('need_support')"><span class="tiny-dot blue"></span>需支持</button><span v-if="hasFilters" class="filter-result">已筛选 {{ total }} 家</span></div>
            <div class="table-wrap" :aria-busy="loading">
              <table class="data-table supplier-table"><thead><tr><th class="supplier-col">供应商</th><th>类别</th><th>等级</th><th>阶段</th><th v-if="showInternalFilters">负责人</th><th>供货目录</th><th>资质状态</th><th>跟进计划</th><th class="align-right">操作</th></tr></thead>
                <tbody><tr v-for="row in suppliers" :key="row.id"><td><button class="supplier-name-button" @click="selectedId = row.id"><span class="supplier-logo" :class="`tone-${row.id % 4}`">{{ row.supplier_name.slice(0, 1) }}</span><span class="supplier-name-text"><strong>{{ row.supplier_name }}</strong><small>{{ row.supplier_code }}</small></span></button></td><td class="nowrap">{{ row.supplier_type }}</td><td><span :class="['grade-label', { 'grade-core': row.grade === 'A级核心' }]">{{ row.grade }}</span></td><td><span :class="['badge', badgeClass(row.stage)]"><span class="badge-dot"></span>{{ row.stage }}</span></td><td v-if="showInternalFilters"><span class="owner-cell"><span class="mini-avatar">{{ personName(users, row.owner_id).slice(0, 1) }}</span>{{ personName(users, row.owner_id) }}</span></td><td><div class="stock-cell"><strong>{{ inventoryInfo(row).count }} <small>项物料</small></strong><span v-if="inventoryInfo(row).tight" class="stock-warning">{{ inventoryInfo(row).tight }} 项紧张</span><span v-else class="muted-text">供货正常</span></div></td><td><div :class="['qualification-cell', { expired: row.qualification_status === 'expired', expiring: row.qualification_status === 'expiring' }]"><span class="tiny-dot" :class="row.qualification_status === 'expired' ? 'red' : row.qualification_status === 'expiring' ? 'amber' : 'green'"></span>{{ ({ expired: '已过期', expiring: '即将到期', valid: '有效', missing: '待完善' })[row.qualification_status] }}<small>{{ formatDate(row.qualification_expire_at) }}</small></div></td><td><div v-if="row.next_followup_at" :class="['followup-cell', { overdue: row.followup_overdue }]"><span>{{ formatDate(row.next_followup_at) }}</span><small v-if="row.followup_overdue">逾期跟进</small><small v-else>计划跟进</small></div><span v-else class="muted-text">—</span></td><td class="align-right"><div class="row-actions"><button class="btn btn-link" @click="selectedId = row.id">详情</button><button v-if="canEdit(user, row)" class="btn btn-link secondary-link" @click="formState = { supplier: row }">编辑</button></div></td></tr></tbody>
              </table>
              <div v-if="!suppliers.length" class="empty-state"><Icon :name="error ? 'alert' : 'box'" :size="32" /><strong>{{ loading ? '正在加载' : error ? '暂时无法加载' : '暂无匹配供应商' }}</strong><p>{{ loading ? '请稍候' : error ? '请检查服务连接后重试' : '试试调整筛选条件，或重置后查看' }}</p><button v-if="!loading && !error && hasFilters" class="btn btn-outline" @click="resetFilters()">重置</button></div>
            </div>
            <div class="pagination"><span>共 <strong>{{ total }}</strong> 家供应商<span class="pagination-sep">·</span>每页<select v-model.number="pageSize" aria-label="每页条数" @change="changePage(1)"><option :value="10">10 条</option><option :value="20">20 条</option><option :value="50">50 条</option></select></span><div class="page-controls"><button class="page-arrow" :disabled="page <= 1 || loading" aria-label="上一页" @click="changePage(page - 1)"><Icon name="chevron" :size="16" class="rotate-180" /></button><button v-for="number in pageCount" :key="number" :class="['page-number', { active: page === number }]" :disabled="loading" :aria-label="`第 ${number} 页`" @click="changePage(number)">{{ number }}</button><button class="page-arrow" :disabled="page >= pageCount || loading" aria-label="下一页" @click="changePage(page + 1)"><Icon name="chevron" :size="16" /></button></div></div>
          </section>
        </template>
        <AuditLog v-if="activeView === 'audit' && canAudit(user)" :key="employeeCode" :api="api" :user="user" :users="users" :refresh-token="refreshToken" />
      </main>
    </div>
    <SupplierDrawer v-if="selectedId && user" :key="`${employeeCode}-${selectedId}`" :supplier-id="selectedId" :user="user" :users="users" :api="api" :refresh-token="refreshToken" @close="selectedId = null" @edit="row => { formState = { supplier: row } }" @changed="changed" />
    <SupplierForm v-if="formState && user" :key="employeeCode" :supplier="formState.supplier" :user="user" :users="users" :api="api" @close="formState = null" @saved="saved" />
    <Transition name="toast"><div v-if="toast" class="toast-message" role="status"><Icon name="check" :size="18" />{{ toast }}</div></Transition>
  </div>
</template>
