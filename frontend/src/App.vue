<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import Icon from './components/Icon.vue'
import SidebarNav from './components/SidebarNav.vue'
import InventoryLedger from './components/InventoryLedger.vue'
import CatalogFilters from './components/CatalogFilters.vue'
import MultiSelect from './components/MultiSelect.vue'
import DashboardCharts from './components/DashboardCharts.vue'
import AuditLog from './components/AuditLog.vue'
import SupplierForm from './components/SupplierForm.vue'
import SupplierDrawer from './components/SupplierDrawer.vue'
import SubCategoryManager from './components/SubCategoryManager.vue'
import { createApi, isAbort } from './lib/api.js'
import { emptyCatalogFilters } from './lib/collections.js'
import { PARTIAL_UPLOAD_MESSAGE } from './lib/attachments.js'
import { catalogLabels } from './lib/catalogLabels.js'
import { DEMO_ACCOUNT_CHOICES, poolOfStage, canSummary, canAudit, canCreate, canExport, canInventory, canOwn, stageAllowed,
  canEdit, badgeClass, formatDate, formatMoney, formatNumber, personName, accountName, accountLabel, sortStaff } from './lib/domain.js'
import { branding, customFields, customText, dictName, features, may, options, pools, product, stageName, stages, statuses, statusSemantic } from './lib/product.js'

const initialParams = new URLSearchParams(window.location.search)
const initialEmployee = initialParams.get('employee')
let pendingInitialUrlFilters = {
  pool: initialParams.get('pool') || '',
  supplier_type: initialParams.getAll('supplier_type').flatMap(v => v.split(',')).map(v => v.trim()).filter(Boolean),
  sub_category: initialParams.getAll('sub_category').flatMap(v => v.split(',')).map(v => v.trim()).filter(Boolean),
}
const employeeCode = ref(initialEmployee || 'EMP003')
const accountChoices = computed(() =>
  !product.value || (product.value.template_code === 'ai_solution' && !initialEmployee)
    ? DEMO_ACCOUNT_CHOICES : users.value)
const users = ref([])
const user = computed(() => users.value.find(item => item.employee_code === employeeCode.value))
const activeView = ref('overview')
const lastPool = ref(null)
const emptyFilters = () => ({
  ...emptyCatalogFilters(), keyword: '', grade: [], overdue: false, need_support: false,
})
const filters = reactive(emptyFilters())
const search = ref('')
const appliedFilters = computed(() => queryFilters())
const page = ref(1)
const pageSize = ref(20)
const suppliers = ref([])
const total = ref(0)
const directoryMetrics = ref(null)
const overviewMetrics = ref(null)
const summary = ref(null)
const subCategoryOptions = ref([])
const alerts = ref(null)
const alertsLoading = ref(false)
const alertsError = ref('')
const activeAlertGroup = ref('overdue')
const inventoryKeyword = ref('')
const inventoryFilters = reactive(emptyCatalogFilters())
const loading = ref(false)
const loadingUser = ref(false)
const error = ref('')
const toast = ref('')
const selectedId = ref(null)
const failedAttachmentSupplierId = ref(null)
const formState = ref(null)
const showSubCategoryManager = ref(false)
const refreshToken = ref(0)
const exporting = ref(false)
let toastTimer
let searchTimer
let controller = new AbortController()
const api = ref(createApi(employeeCode.value, controller.signal))
let identityVersion = 0
let requestVersion = 0
let overviewVersion = 0
let subOptionsVersion = 0
let alertsVersion = 0
let resettingFilters = false

const canManage = computed(() => canExport(user.value))
const canManageSubCategories = computed(() => user.value?.role === 'company_leader')
const showInternalFilters = computed(() => may(user.value, 'internal_directory'))
const currentPool = computed(() => Object.hasOwn(pools.value, activeView.value) ? pools.value[activeView.value] : undefined)
const activeStages = computed(() => currentPool.value?.stages.filter(stage => stageAllowed(user.value, stage)) ?? [])
const entity = computed(() => branding.value?.entity_label || '供应商')
const listFields = computed(() => customFields.value.filter(field => field.show_in_list &&
  suppliers.value.some(row => Object.hasOwn(row.extra_fields || {}, field.code))))
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const pageNumbers = computed(() => {
  const start = Math.max(1, Math.min(page.value - 2, pageCount.value - 4))
  return Array.from({ length: Math.min(5, pageCount.value) }, (_, index) => start + index)
})
const hasFilters = computed(() => Boolean(filters.keyword.trim())
  || Object.keys(appliedFilters.value).some(key => key !== 'pool'))
const ownerOptions = computed(() => showInternalFilters.value ? users.value.filter(canOwn) : [])
const workspaceViews = computed(() => ({
  directory: `${entity.value}名录`, inventory: '供货与库存台账', overview: `${entity.value}总览`,
  ...(features.value.enable_alert_overview_page && may(user.value, 'read_alerts') ? { alerts: '预警总览' } : {}),
  audit: '审计日志',
}))
const primaryView = computed(() => currentPool.value ? 'directory' : activeView.value)
const primaryTabs = computed(() => Object.entries(workspaceViews.value).filter(([view]) => {
  if (view === 'audit') return canAudit(user.value)
  if (view === 'inventory') return canInventory(user.value)
  return may(user.value, 'read_suppliers')
}))
const poolTabs = computed(() => Object.entries(pools.value).filter(([, pool]) =>
  pool.stages.some(stage => stageAllowed(user.value, stage))))
const viewName = computed(() => currentPool.value?.label || workspaceViews.value[activeView.value])

function availablePool(preferred) {
  return poolTabs.value.some(([view]) => view === preferred) ? preferred : poolTabs.value[0]?.[0]
}

const chartSummary = computed(() => {
  if (summary.value) return summary.value
  if (overviewMetrics.value) {
    return {
      total: overviewMetrics.value.total,
      by_stage: overviewMetrics.value.by_stage,
      by_type: overviewMetrics.value.by_type,
      by_grade: overviewMetrics.value.by_grade,
    }
  }
  return { total: 0, by_stage: {}, by_type: {}, by_grade: {} }
})

const overviewKpis = computed(() => {
  const metrics = summary.value || overviewMetrics.value
  const totalCount = metrics?.total
  const topGrade = options('grade')[0]
  const topGradeRatio = summary.value
    ? Math.round((Number(summary.value.a_grade_ratio) || 0) * 100)
    : overviewMetrics.value?.total
      ? Math.round((overviewMetrics.value.top_grade_count || 0) * 100 / overviewMetrics.value.total)
      : 0
  const qualAlertCount = (metrics?.qualification_expiring_count || 0) + (metrics?.qualification_expired_count || 0)
  const canOpenDirectory = poolTabs.value.length > 0
  const canOpenAlerts = features.value.enable_alert_overview_page && may(user.value, 'read_alerts')
  const qualTarget = canOpenAlerts
    ? { view: 'alerts', alertGroup: (metrics?.qualification_expired_count || 0) > 0 ? 'qualification_expired' : 'qualification_expiring' }
    : canOpenDirectory
      ? { view: 'directory', qualification_status: product.value?.rules.allow_multi_select_filters === false ? ['expired'] : ['expiring', 'expired'] }
      : undefined
  const tightTarget = canInventory(user.value)
    ? { view: 'inventory', item_status: statuses('tight').slice(0, 1) }
    : canOpenAlerts
      ? { view: 'alerts', alertGroup: 'tight_inventory' }
      : undefined
  return [
    { label: entity.value, value: totalCount ?? '—', unit: '家',
      target: canOpenDirectory ? { view: 'directory' } : undefined },
    ...qualifiedMetrics(metrics),
    { label: `${topGrade?.label?.match(/^[A-Z]级/u)?.[0] ?? topGrade?.label ?? '最高等级'}占比`,
      value: metrics ? topGradeRatio : '—', unit: '%',
      target: canOpenDirectory && topGrade ? { view: 'directory', grade: [topGrade.value] } : undefined },
    ...(summary.value?.estimated_annual_amount != null ? [{ label: '预估年采额', value: formatMoney(summary.value.estimated_annual_amount),
      unit: branding.value.currency_symbol, amount: true }] : []),
    ...(features.value.enable_qualification_tracking ? [{ label: '临期及过期',
      value: metrics ? qualAlertCount : '—', unit: '家', warning: true, target: qualTarget }] : []),
    { label: '库存紧张', value: metrics?.tight_inventory_count ?? '—', unit: '项', warning: true,
      target: tightTarget },
  ]
})

function qualifiedMetrics(metrics) {
  const qualified = stages.value.filter(stage => stage.is_qualified)
  if (!qualified.length) return []
  const view = poolOfStage(qualified[0].code)
  return [{ label: qualified.length === 1 ? qualified[0].name : '合格阶段',
    value: metrics?.qualified_count ?? '—', unit: '家',
    target: view && qualified.some(stage => stageAllowed(user.value, stage.code)) ? { view } : undefined }]
}

const directoryKpis = computed(() => {
  const metrics = directoryMetrics.value
  const qualAlertCount = (metrics?.qualification_expiring_count || 0) + (metrics?.qualification_expired_count || 0)
  const qualFilter = product.value?.rules.allow_multi_select_filters === false ? ['expired'] : ['expiring', 'expired']
  return [
    { label: entity.value, value: total.value, unit: '家' },
    ...(features.value.enable_qualification_tracking ? [{ label: '临期及过期',
      value: metrics ? qualAlertCount : '—', unit: '家', warning: true,
      target: { view: activeView.value, qualification_status: qualFilter } }] : []),
    { label: '逾期跟进', value: metrics?.overdue_count ?? '—', unit: '家', warning: true,
      target: { view: activeView.value, overdue: true } },
    { label: '目录条目', value: metrics?.item_count ?? '—', unit: '项',
      target: canInventory(user.value) ? { view: 'inventory' } : undefined },
  ]
})

const alertGroups = computed(() => [
  ['overdue', '逾期跟进'],
  ...(features.value.enable_qualification_tracking ? [['qualification_expiring', '即将到期'], ['qualification_expired', '已过期']] : []),
  ['tight_inventory', '库存紧张'],
])
const activeAlertLabel = computed(() => alertGroups.value.find(([key]) => key === activeAlertGroup.value)?.[1] || '预警明细')
const activeAlertRows = computed(() => alerts.value?.[activeAlertGroup.value] || [])

function notify(message) { toast.value = message; clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.value = '' }, 4000) }

async function loadSubCategoryOptions() {
  if (!may(user.value, 'read_suppliers')) {
    subCategoryOptions.value = []
    return
  }
  const version = ++subOptionsVersion
  const identity = identityVersion
  const currentApi = api.value
  try {
    const data = await currentApi.get('/suppliers/sub-category-options')
    if (version !== subOptionsVersion || identity !== identityVersion) return
    subCategoryOptions.value = Array.isArray(data?.items) ? data.items : []
  } catch (cause) {
    if (version === subOptionsVersion && identity === identityVersion && !isAbort(cause)) {
      // Fallback to enabled preset definitions when option endpoint fails transiently
      subCategoryOptions.value = options('sub_category').map(item => ({
        code: item.value, name: item.label,
        parent_code: product.value?.dictionaries.find(entry => entry.dict_type === 'sub_category' && entry.code === item.value)?.parent_code || null,
        source: 'preset', reference_count: 0,
      }))
    }
  }
}

function reconcileSubCategoryFilters(target) {
  const allowMulti = product.value?.rules.allow_multi_select_filters !== false
  const validCategories = new Set(options('category', true).map(item => item.value))
  let types = [...new Set((target.supplier_type || []).filter(code => validCategories.has(code)))]
  if (!allowMulti && types.length > 1) types = types.slice(0, 1)
  let subs = [...new Set(target.sub_category || [])]
  if (subs.length && !types.length) {
    const matchedParents = [...new Set(
      subs.flatMap(code => subCategoryOptions.value
        .filter(item => item.code === code && item.parent_code && item.parent_code !== '__other__' && validCategories.has(item.parent_code))
        .map(item => item.parent_code)),
    )]
    types = allowMulti ? matchedParents : matchedParents.slice(0, 1)
  }
  if (!types.length) {
    subs = []
  } else {
    const validForTypes = new Set(
      subCategoryOptions.value
        .filter(item => types.includes(item.parent_code) || item.parent_code === '__other__')
        .map(item => item.code),
    )
    const hasPrimaryChildren = subCategoryOptions.value.some(item => types.includes(item.parent_code))
    subs = hasPrimaryChildren ? subs.filter(code => validForTypes.has(code)) : []
    if (!allowMulti && subs.length > 1) subs = subs.slice(0, 1)
  }
  target.supplier_type = types
  target.sub_category = subs
}

function queryFilters(keywordOverride = null) {
  const keywordValue = (keywordOverride === null ? search.value : keywordOverride).trim()
  const values = { ...filters, keyword: keywordValue, pool: currentPool.value ? activeView.value : null }
  if (!showInternalFilters.value) delete values.owner_id
  if (!showInternalFilters.value) delete values.need_support
  return Object.fromEntries(Object.entries(values).filter(([, value]) => Array.isArray(value) ? value.length : Boolean(value)))
}

async function loadOverview() {
  if (!may(user.value, 'read_suppliers')) return
  const version = ++overviewVersion
  const identity = identityVersion
  const currentApi = api.value
  loading.value = true
  error.value = ''
  const queries = [currentApi.get('/suppliers', { page: 1, page_size: 1 })]
  if (canSummary(user.value)) queries.push(currentApi.get('/suppliers/summary'))
  const results = await Promise.allSettled(queries)
  if (version !== overviewVersion || identity !== identityVersion) return
  if (results[0].status === 'fulfilled') {
    overviewMetrics.value = results[0].value.metrics || null
  } else if (!isAbort(results[0].reason)) {
    overviewMetrics.value = null
    error.value = results[0].reason.message || '连接失败，请稍后重试'
  }
  summary.value = results[1]?.status === 'fulfilled' ? results[1].value : null
  const extraError = results.slice(1).find(result => result.status === 'rejected' && !isAbort(result.reason))
  if (extraError && !error.value) error.value = `部分数据未加载：${extraError.reason.message}`
  loading.value = false
}

async function loadDirectory() {
  if (!may(user.value, 'read_suppliers') || !currentPool.value) return
  const version = ++requestVersion
  const identity = identityVersion
  const currentApi = api.value
  loading.value = true
  error.value = ''
  try {
    const data = await currentApi.get('/suppliers', {
      ...appliedFilters.value,
      page: page.value,
      page_size: pageSize.value,
    })
    if (version !== requestVersion || identity !== identityVersion) return
    total.value = data.total
    directoryMetrics.value = data.metrics || null
    const maxPage = Math.max(1, Math.ceil(data.total / pageSize.value))
    if (page.value > maxPage) {
      page.value = maxPage
      return
    }
    suppliers.value = data.items
  } catch (cause) {
    if (version === requestVersion && identity === identityVersion && !isAbort(cause)) {
      suppliers.value = []
      total.value = 0
      directoryMetrics.value = null
      error.value = cause.message || '连接失败，请稍后重试'
    }
  } finally {
    if (version === requestVersion && identity === identityVersion) loading.value = false
  }
}

async function loadAlerts() {
  if (!may(user.value, 'read_alerts')) return
  const version = ++alertsVersion
  const identity = identityVersion
  alertsLoading.value = true
  alertsError.value = ''
  try {
    const data = await api.value.get('/suppliers/alerts')
    if (version === alertsVersion && identity === identityVersion) {
      alerts.value = data
      if (!alertGroups.value.some(([key]) => key === activeAlertGroup.value)) {
        activeAlertGroup.value = alertGroups.value[0]?.[0] || 'overdue'
      }
    }
  } catch (cause) {
    if (version === alertsVersion && identity === identityVersion && !isAbort(cause)) {
      alertsError.value = cause.message || '预警加载失败，请稍后重试'
    }
  } finally {
    if (version === alertsVersion && identity === identityVersion) alertsLoading.value = false
  }
}

function loadCurrentView() {
  if (activeView.value === 'overview') return loadOverview()
  if (currentPool.value) return loadDirectory()
  if (activeView.value === 'alerts') return loadAlerts()
  return Promise.resolve()
}

async function changeIdentity() {
  const version = ++identityVersion
  requestVersion++; overviewVersion++; subOptionsVersion++; alertsVersion++
  clearTimeout(searchTimer)
  controller.abort(); controller = new AbortController(); api.value = createApi(employeeCode.value, controller.signal)
  users.value = []
  suppliers.value = []; total.value = 0; directoryMetrics.value = null
  overviewMetrics.value = null; summary.value = null; subCategoryOptions.value = []
  alerts.value = null; alertsError.value = ''; alertsLoading.value = false
  inventoryKeyword.value = ''; Object.assign(inventoryFilters, emptyCatalogFilters())
  selectedId.value = null; formState.value = null; showSubCategoryManager.value = false; error.value = ''; toast.value = ''; exporting.value = false
  failedAttachmentSupplierId.value = null
  resettingFilters = true
  clearFilterState()
  loading.value = false; loadingUser.value = true
  try {
    const [directory, configuration] = await Promise.all([api.value.get('/users'), api.value.get('/meta/config')])
    if (version !== identityVersion) return
    product.value = configuration
    document.title = configuration.branding.app_title
    users.value = sortStaff(directory)
    if (!user.value) throw new Error('账号不可用，请重新选择')
    await loadSubCategoryOptions()
    if (version !== identityVersion) return
    if (pendingInitialUrlFilters) {
      const urlInit = pendingInitialUrlFilters
      pendingInitialUrlFilters = null
      if (urlInit.pool || urlInit.supplier_type.length || urlInit.sub_category.length) {
        const targetPool = availablePool(urlInit.pool || lastPool.value)
        if (targetPool) {
          activeView.value = targetPool
          lastPool.value = targetPool
          filters.supplier_type = urlInit.supplier_type
          filters.sub_category = urlInit.sub_category
          reconcileSubCategoryFilters(filters)
        }
      }
    }
    if (currentPool.value) {
      activeView.value = availablePool(activeView.value)
      lastPool.value = activeView.value
    } else if (!primaryTabs.value.some(([view]) => view === activeView.value)) {
      activeView.value = primaryTabs.value.find(([view]) => view === 'overview')?.[0] || primaryTabs.value[0]?.[0]
    }
    if (!alertGroups.value.some(([key]) => key === activeAlertGroup.value)) {
      activeAlertGroup.value = alertGroups.value[0]?.[0] || 'overdue'
    }
    await nextTick()
    resettingFilters = false
    await loadCurrentView()
  } catch (cause) {
    resettingFilters = false
    if (!isAbort(cause) && version === identityVersion) error.value = cause.message || '连接失败，请稍后重试'
  } finally { if (version === identityVersion) loadingUser.value = false }
}

function clearFilterState() {
  clearTimeout(searchTimer)
  Object.assign(filters, emptyFilters())
  search.value = ''
  page.value = 1
}

async function resetFilters() {
  resettingFilters = true
  clearFilterState()
  await nextTick()
  resettingFilters = false
  if (currentPool.value) loadDirectory()
}

function submitDirectorySearch() {
  clearTimeout(searchTimer)
  const changed = search.value !== filters.keyword
  search.value = filters.keyword
  if (page.value !== 1) page.value = 1
  else if (!changed && currentPool.value) loadDirectory()
}

function changePage(next) {
  if (!loading.value && next >= 1 && next <= pageCount.value) page.value = next
}

async function navigate({ view: targetView, alertGroup, ...conditions }) {
  if (!user.value) return
  const view = targetView === 'directory' ? availablePool(lastPool.value) : targetView
  const allowed = Object.hasOwn(pools.value, view) ? poolTabs.value : primaryTabs.value
  if (!allowed.some(([key]) => key === view)) return
  selectedId.value = null; formState.value = null
  resettingFilters = true
  if (view !== activeView.value || Object.keys(conditions).length) clearFilterState()
  activeView.value = view
  if (Object.hasOwn(pools.value, view)) {
    lastPool.value = view
    Object.assign(filters, conditions)
    reconcileSubCategoryFilters(filters)
    search.value = filters.keyword || ''
  }
  if (view === 'inventory' && conditions.item_status) {
    Object.assign(inventoryFilters, emptyCatalogFilters(), conditions)
    inventoryKeyword.value = ''
  }
  if (view === 'alerts' && alertGroup && alertGroups.value.some(([key]) => key === alertGroup)) {
    activeAlertGroup.value = alertGroup
  }
  await nextTick()
  resettingFilters = false
  await loadCurrentView()
}

function openChartFilter(conditions) {
  const view = conditions.stage ? poolOfStage(conditions.stage[0]) : availablePool(lastPool.value)
  navigate({ view, ...conditions })
}

async function moveToSupplierPool(stage) {
  const pool = poolOfStage(stage)
  if (pool && pool !== activeView.value) {
    resettingFilters = true
    clearFilterState()
    activeView.value = pool
    lastPool.value = pool
    await nextTick()
    resettingFilters = false
  }
}

async function exportCsv() {
  if (!canManage.value || exporting.value) return
  const identity = identityVersion; exporting.value = true
  try {
    const blob = await api.value.export(queryFilters(filters.keyword))
    if (identity !== identityVersion) return
    const url = URL.createObjectURL(blob); const anchor = document.createElement('a')
    anchor.href = url; anchor.download = `供应商名录-${new Date().toISOString().slice(0, 10)}.csv`; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); notify('导出成功')
  } catch (cause) { if (!isAbort(cause) && identity === identityVersion) notify(cause.message || '导出失败') }
  finally { if (identity === identityVersion) exporting.value = false }
}

async function saved(row, failedAttachments) {
  if (formState.value?.supplier?.stage !== row.stage) await moveToSupplierPool(row.stage)
  formState.value = null
  failedAttachmentSupplierId.value = failedAttachments ? row.id : null
  notify(failedAttachments ? PARTIAL_UPLOAD_MESSAGE : '供应商已保存')
  selectedId.value = row.id
  await loadSubCategoryOptions()
  resettingFilters = true
  reconcileSubCategoryFilters(filters)
  reconcileSubCategoryFilters(inventoryFilters)
  await nextTick()
  resettingFilters = false
  refreshToken.value++
  await loadCurrentView()
}

async function changed(stage) {
  if (stage) await moveToSupplierPool(stage)
  await loadSubCategoryOptions()
  resettingFilters = true
  reconcileSubCategoryFilters(filters)
  reconcileSubCategoryFilters(inventoryFilters)
  await nextTick()
  resettingFilters = false
  refreshToken.value++
  await loadCurrentView()
  notify('更新成功')
}

async function onSubCategoriesManaged(message) {
  const identity = identityVersion
  try {
    const configuration = await api.value.get('/meta/config')
    if (identity !== identityVersion) return
    product.value = configuration
  } catch (cause) {
    if (isAbort(cause) || identity !== identityVersion) return
  }
  await loadSubCategoryOptions()
  if (identity !== identityVersion) return
  resettingFilters = true
  reconcileSubCategoryFilters(filters)
  reconcileSubCategoryFilters(inventoryFilters)
  await nextTick()
  resettingFilters = false
  refreshToken.value++
  await loadCurrentView()
  if (message) notify(message)
}

function attachmentsUploaded(supplierId, complete) {
  if (complete && failedAttachmentSupplierId.value === supplierId) failedAttachmentSupplierId.value = null
}
function inventoryInfo(row) { const items = row.items || []; return { count: items.length, tight: items.filter(item => statuses('tight').includes(item.status)).length } }
function inventoryStatusClass(status) { return ({ tight: 'is-warning', paused: 'is-danger' })[statusSemantic(status)] || 'is-normal' }

watch(() => filters.keyword, value => {
  if (resettingFilters) return
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { search.value = value }, 300)
})
watch(appliedFilters, () => {
  if (resettingFilters || !currentPool.value) return
  if (page.value !== 1) page.value = 1
  else loadDirectory()
}, { deep: true })
watch([page, pageSize], () => {
  if (resettingFilters || !currentPool.value) return
  loadDirectory()
})
watch(employeeCode, changeIdentity, { immediate: true })
onBeforeUnmount(() => { controller.abort(); clearTimeout(toastTimer); clearTimeout(searchTimer) })
</script>

<template>
  <div class="app-shell">
    <SidebarNav @open="navigate({ view: 'overview' })" />
    <div class="workspace">
      <header class="topbar">
        <nav class="breadcrumbs" aria-label="面包屑">
          <span>{{ entity }}管理</span><span class="breadcrumb-separator" aria-hidden="true">/</span>
          <template v-if="currentPool"><span>{{ entity }}名录</span><span class="breadcrumb-separator" aria-hidden="true">/</span></template>
          <span class="current-crumb" aria-current="page">{{ viewName }}</span>
        </nav>
        <div class="header-right"><label class="account-menu" for="account-select"><span class="avatar" aria-hidden="true">{{ accountName(user).slice(0, 1) }}</span><select id="account-select" v-model="employeeCode" aria-label="账号菜单"><option v-for="person in accountChoices" :key="person.employee_code" :value="person.employee_code">{{ accountLabel(person) }}</option></select></label></div>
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
          <div class="view-heading"><h2>{{ entity }}总览</h2><button class="btn btn-outline" :disabled="loading" @click="loadOverview"><Icon name="refresh" :size="14" />刷新</button></div>
          <section class="kpi-grid overview-metrics" :class="{ 'has-amount': overviewKpis.some(card => card.amount) }" :style="{ '--metric-columns': overviewKpis.length }" aria-label="供应商关键指标"><article v-for="card in overviewKpis" :key="card.label" :class="['kpi-card', { 'metric-clickable': card.target, 'amount-card': card.amount }]" :role="card.target ? 'button' : undefined" :tabindex="card.target ? 0 : undefined" :aria-label="card.target ? `查看${card.label}` : undefined" @click="card.target && navigate(card.target)" @keydown.enter.prevent="card.target && navigate(card.target)" @keydown.space.prevent="card.target && navigate(card.target)"><div class="kpi-top"><span>{{ card.label }}</span><Icon v-if="card.target" name="chevron" :size="12" class="kpi-arrow" /></div><div :class="['kpi-value', { 'metric-warning': card.warning && Number(card.value) > 0 }]"><span>{{ card.value }}</span><small>{{ card.unit }}</small></div></article></section>
          <DashboardCharts :key="employeeCode" :summary="chartSummary" :loading="loading"
            @navigate-stage="stage => openChartFilter({ stage: [stage] })"
            @navigate-type="supplier_type => openChartFilter({ supplier_type: [supplier_type] })"
            @navigate-grade="grade => openChartFilter({ grade: [grade] })" />
        </template>
        <template v-if="currentPool && user">
          <section class="kpi-grid four-cards directory-metrics" :style="{ '--directory-columns': directoryKpis.length }" aria-label="名录核心指标"><article v-for="card in directoryKpis" :key="card.label" :class="['kpi-card', { 'metric-clickable': card.target }]" :role="card.target ? 'button' : undefined" :tabindex="card.target ? 0 : undefined" :aria-label="card.target ? `筛选${card.label}` : undefined" @click="card.target && navigate(card.target)" @keydown.enter.prevent="card.target && navigate(card.target)" @keydown.space.prevent="card.target && navigate(card.target)"><div class="kpi-top"><span>{{ card.label }}</span><Icon v-if="card.target" name="chevron" :size="12" class="kpi-arrow" /></div><div :class="['kpi-value', { 'metric-warning': card.warning && Number(card.value) > 0 }]"><span>{{ card.value }}</span><small>{{ card.unit }}</small></div></article></section>
          <section class="panel supplier-panel">
            <div class="supplier-panel-heading"><div class="title-inline"><h2>{{ currentPool.label }}</h2><span class="count-badge">{{ total }}</span></div><div class="toolbar-actions"><button v-if="canManageSubCategories" class="btn btn-outline" :disabled="loadingUser" @click="showSubCategoryManager = true"><Icon name="layers" :size="15" />二级分类管理</button><button v-if="canManage" class="btn btn-outline" :disabled="exporting || loadingUser" @click="exportCsv"><Icon name="export" :size="16" />{{ exporting ? '导出中' : '导出' }}</button><button v-if="canCreate(user)" class="btn btn-primary" @click="formState = { supplier: null }"><Icon name="plus" :size="16" />新建</button></div></div>
            <form class="filters directory-filters" aria-label="名录筛选" @submit.prevent="submitDirectorySearch">
              <div class="search-field"><Icon name="search" :size="16" /><input v-model="filters.keyword" type="search" placeholder="搜索供应商名称、编码" aria-label="搜索供应商" /></div>
              <CatalogFilters :filters="filters" :sub-category-options="subCategoryOptions" :owners="ownerOptions" :stages="activeStages" />
              <MultiSelect v-model="filters.grade" label="供应商等级" placeholder="全部等级" :multiple="product.rules.allow_multi_select_filters" :options="options('grade', true)" />
              <label class="support-filter"><input v-model="filters.overdue" type="checkbox" />逾期跟进</label>
              <label v-if="showInternalFilters" class="support-filter"><input v-model="filters.need_support" type="checkbox" aria-label="需支持" />需支持</label>
              <button class="btn btn-outline" type="button" @click="resetFilters"><Icon name="refresh" :size="15" />重置</button>
            </form>
            <div class="table-wrap" :aria-busy="loading">
              <table class="data-table supplier-table">
                <thead><tr>
                  <th>{{ entity }}</th><th class="type-col">类别</th><th class="grade-col">等级</th><th class="stage-col">阶段</th>
                  <th v-if="showInternalFilters" class="owner-col">负责人</th><th class="stock-col align-right">供货目录</th>
                  <th v-if="features.enable_qualification_tracking" class="qualification-col">资质状态</th><th class="followup-col">最近跟进</th><th v-for="field in listFields" :key="field.code">{{ field.name }}</th><th class="actions-col align-right">操作</th>
                </tr></thead>
                <tbody><tr v-for="row in suppliers" :key="row.id"><td><button class="supplier-name-button" @click="selectedId = row.id"><span class="supplier-name-text"><strong :title="row.supplier_name">{{ row.supplier_name }}</strong><small class="mono">{{ row.supplier_code }}</small></span></button></td><td class="nowrap">{{ dictName('category', row.supplier_type) }}<small v-if="row.sub_category" class="supplier-category-detail" :title="row.sub_category">{{ dictName('sub_category', row.sub_category) }}</small></td><td><span class="grade-label">{{ dictName('grade', row.grade) }}</span></td><td><span :class="['badge', badgeClass(row.stage)]"><span class="badge-dot"></span>{{ stageName(row.stage) }}</span></td><td v-if="showInternalFilters"><span class="owner-cell">{{ personName(users, row.owner_id) }}</span></td><td class="align-right"><div class="stock-cell"><strong>{{ inventoryInfo(row).count }} <small>项{{ catalogLabels(row.supplier_type).entity }}</small></strong><span v-if="inventoryInfo(row).tight" class="stock-warning">{{ inventoryInfo(row).tight }} 项紧张</span><span v-else class="muted-text">供货正常</span></div></td><td v-if="features.enable_qualification_tracking"><div :class="['qualification-cell', { expired: row.qualification_status === 'expired', expiring: row.qualification_status === 'expiring' }]"><span class="tiny-dot" :class="row.qualification_status === 'expired' ? 'red' : row.qualification_status === 'expiring' ? 'amber' : 'neutral'"></span>{{ dictName('qualification_status', row.qualification_status) }}<small class="numeric">{{ formatDate(row.qualification_expire_at) }}</small></div></td><td><div v-if="row.last_followup_at || row.created_at" :class="['followup-cell', { overdue: row.followup_overdue }]"><span class="numeric">{{ formatDate(row.last_followup_at || row.created_at) }}</span><small v-if="row.followup_overdue">逾期跟进</small><small v-else>{{ row.last_followup_at ? '跟进' : '建档' }}</small></div><span v-else class="muted-text">—</span></td><td v-for="field in listFields" :key="field.code" class="custom-cell">{{ customText(row.extra_fields?.[field.code]) }}</td><td class="align-right"><div class="row-actions"><button class="btn btn-link" @click="selectedId = row.id">详情</button><button v-if="canEdit(user, row)" class="btn btn-link secondary-link" @click="formState = { supplier: row }">编辑</button></div></td></tr></tbody>
              </table>
              <div v-if="!suppliers.length" class="empty-state"><Icon :name="error ? 'alert' : 'box'" :size="32" /><strong>{{ loading ? '正在加载' : error ? '暂时无法加载' : '暂无匹配供应商' }}</strong><p>{{ loading ? '请稍候' : error ? '请检查服务连接后重试' : hasFilters ? '请调整筛选条件' : '当前范围暂无供应商' }}</p></div>
            </div>
            <div class="pagination"><span>共 <strong>{{ total }}</strong> 家供应商<span class="pagination-sep">·</span>每页<select v-model.number="pageSize" aria-label="每页条数" @change="page = 1"><option :value="10">10 条</option><option :value="20">20 条</option><option :value="50">50 条</option></select></span><div class="page-controls"><button class="page-arrow" :disabled="page <= 1 || loading" aria-label="上一页" @click="changePage(page - 1)"><Icon name="chevron" :size="16" class="rotate-180" /></button><button v-for="number in pageNumbers" :key="number" :class="['page-number', { active: page === number }]" :aria-current="page === number ? 'page' : undefined" :disabled="loading" :aria-label="`第 ${number} 页`" @click="changePage(number)">{{ number }}</button><span v-if="pageCount > 5" class="page-total">/ {{ pageCount }}</span><button class="page-arrow" :disabled="page >= pageCount || loading" aria-label="下一页" @click="changePage(page + 1)"><Icon name="chevron" :size="16" /></button></div></div>
          </section>
        </template>
        <section v-if="activeView === 'alerts' && user" class="panel alerts-panel" aria-labelledby="alerts-heading" :aria-busy="alertsLoading">
          <header class="panel-header">
            <div class="title-inline"><h2 id="alerts-heading">预警总览</h2><span v-if="alerts" class="count-badge">{{ activeAlertLabel }} · {{ activeAlertRows.length }} 项</span></div>
            <button type="button" class="btn btn-outline" :disabled="alertsLoading" @click="loadAlerts"><Icon name="refresh" :size="14" />刷新</button>
          </header>
          <div v-if="alertsError" class="error-banner alerts-error" role="alert"><Icon name="alert" :size="16" /><span>{{ alertsError }}</span><button type="button" class="btn btn-outline" @click="loadAlerts">重试</button></div>
          <div class="kpi-grid alerts-metrics" :style="{ '--alert-columns': alertGroups.length }" role="tablist" aria-label="预警分组">
            <button v-for="[key, label] in alertGroups" :key="key" type="button" role="tab"
              :aria-selected="activeAlertGroup === key"
              :class="['kpi-card', 'metric-clickable', 'alert-tab-card', { active: activeAlertGroup === key }]"
              @click="activeAlertGroup = key">
              <div class="kpi-top">{{ label }}</div>
              <div :class="['kpi-value', { 'metric-warning': (alerts?.[key]?.length ?? 0) > 0 }]">
                <span>{{ alertsLoading && !alerts ? '—' : (alerts?.[key]?.length ?? 0) }}</span>
                <small>{{ key === 'tight_inventory' ? '项' : '家' }}</small>
              </div>
            </button>
          </div>
          <div class="table-wrap">
            <table v-if="activeAlertGroup === 'tight_inventory'" class="data-table alerts-table" aria-label="库存紧张预警明细">
              <thead><tr><th>SKU 编码</th><th>物料 / 服务</th><th>所属{{ entity }}</th><th class="align-right">可用库存</th><th class="align-right">起订量</th><th>交付时效</th><th>库存状态</th><th class="actions-col align-right">操作</th></tr></thead>
              <tbody>
                <tr v-for="row in activeAlertRows" :key="row.id">
                  <td class="mono">{{ row.sku_code }}</td>
                  <td><div class="supplier-name-text"><strong :title="row.item_name">{{ row.item_name }}</strong><small :title="row.spec">{{ row.spec || '—' }}</small></div></td>
                  <td><button type="button" class="supplier-name-button" @click="selectedId = row.supplier_id"><span class="supplier-name-text"><strong :title="row.supplier_name">{{ row.supplier_name }}</strong><small class="mono">{{ row.supplier_code }}</small></span></button></td>
                  <td class="align-right numeric stock-warning">{{ formatNumber(row.available_stock) }}</td>
                  <td class="align-right numeric">{{ formatNumber(row.moq) }}</td>
                  <td><span v-if="catalogLabels(row.supplier_type).textTiming">{{ row.completion_time_metric || '—' }}</span><span v-else class="numeric">{{ row.lead_time_days == null ? '—' : `${formatNumber(row.lead_time_days)} 天` }}</span></td>
                  <td><span class="alert-item-status" :class="inventoryStatusClass(row.status)"><i aria-hidden="true"></i>{{ dictName('item_status', row.status) }}</span></td>
                  <td class="align-right"><button type="button" class="btn btn-link" @click="selectedId = row.supplier_id">详情</button></td>
                </tr>
              </tbody>
            </table>
            <table v-else class="data-table alerts-table" :aria-label="`${activeAlertLabel}预警明细`">
              <thead><tr><th>{{ entity }}</th><th class="type-col">类别</th><th class="stage-col">阶段</th><th v-if="showInternalFilters" class="owner-col">负责人</th><th v-if="features.enable_qualification_tracking" class="qualification-col">资质状态</th><th class="followup-col">下次跟进</th><th class="actions-col align-right">操作</th></tr></thead>
              <tbody>
                <tr v-for="row in activeAlertRows" :key="row.id">
                  <td><button type="button" class="supplier-name-button" @click="selectedId = row.id"><span class="supplier-name-text"><strong :title="row.supplier_name">{{ row.supplier_name }}</strong><small class="mono">{{ row.supplier_code }}</small></span></button></td>
                  <td class="nowrap">{{ dictName('category', row.supplier_type) }}<small v-if="row.sub_category" class="supplier-category-detail">{{ dictName('sub_category', row.sub_category) }}</small></td>
                  <td><span :class="['badge', badgeClass(row.stage)]"><span class="badge-dot"></span>{{ stageName(row.stage) }}</span></td>
                  <td v-if="showInternalFilters"><span class="owner-cell">{{ personName(users, row.owner_id) }}</span></td>
                  <td v-if="features.enable_qualification_tracking"><div :class="['qualification-cell', { expired: row.qualification_status === 'expired', expiring: row.qualification_status === 'expiring' }]"><span class="tiny-dot" :class="row.qualification_status === 'expired' ? 'red' : row.qualification_status === 'expiring' ? 'amber' : 'neutral'"></span>{{ dictName('qualification_status', row.qualification_status) }}<small class="numeric">{{ formatDate(row.qualification_expire_at) }}</small></div></td>
                  <td><div v-if="row.next_followup_at" :class="['followup-cell', { overdue: row.followup_overdue }]"><span class="numeric">{{ formatDate(row.next_followup_at) }}</span><small v-if="row.followup_overdue">逾期跟进</small></div><span v-else class="muted-text">—</span></td>
                  <td class="align-right"><button type="button" class="btn btn-link" @click="selectedId = row.id">详情</button></td>
                </tr>
              </tbody>
            </table>
            <div v-if="!activeAlertRows.length" class="empty-state" role="status">
              <Icon name="check" :size="28" />
              <strong>{{ alertsLoading ? '正在加载预警…' : `暂无${activeAlertLabel}预警` }}</strong>
            </div>
          </div>
        </section>
        <InventoryLedger v-if="activeView === 'inventory' && canInventory(user)" :key="employeeCode" :user="user" :api="api" v-model:keyword="inventoryKeyword" :filters="inventoryFilters" :sub-category-options="subCategoryOptions" :owners="ownerOptions" :refresh-token="refreshToken" @open-supplier="id => { selectedId = id }" />
        <AuditLog v-if="activeView === 'audit' && canAudit(user)" :key="employeeCode" :api="api" :user="user" :users="users" :refresh-token="refreshToken" />
      </main>
    </div>
    <SupplierDrawer v-if="selectedId && user" :key="`${employeeCode}-${selectedId}`" :supplier-id="selectedId" :user="user" :users="users" :api="api" :attachment-failed="failedAttachmentSupplierId === selectedId" :refresh-token="refreshToken" @close="selectedId = null" @edit="row => { formState = { supplier: row } }" @changed="changed" @attachments-uploaded="attachmentsUploaded" />
    <SupplierForm v-if="formState && user" :key="employeeCode" :supplier="formState.supplier" :user="user" :users="users" :api="api" @close="formState = null" @saved="saved" />
    <SubCategoryManager v-if="showSubCategoryManager && canManageSubCategories && user" :key="employeeCode" :api="api" @close="showSubCategoryManager = false" @updated="onSubCategoriesManaged" />
    <Transition name="toast"><div v-if="toast" class="toast-message" role="status"><Icon name="check" :size="18" />{{ toast }}</div></Transition>
  </div>
</template>
