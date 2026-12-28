<script setup>
import { computed, ref, watch } from 'vue'
import Icon from './Icon.vue'
import CatalogFilters from './CatalogFilters.vue'
import { isLeadership, isAdmin, POOLS, STAGES, formatMoney, formatNumber } from '../lib/domain.js'
import { emptyCatalogFilters, matchesCatalog } from '../lib/collections.js'
import { saveDownload } from '../lib/attachments.js'
import { catalogLabels } from '../lib/catalogLabels.js'

const props = defineProps({
  items: { type: Array, default: () => [] },
  loading: Boolean,
  error: { type: String, default: '' },
  user: { type: Object, default: null },
  api: Object,
  filters: { type: Object, required: true },
  subCategories: Array,
  owners: Array,
  keyword: { type: String, default: '' },
})
const emit = defineEmits(['update:keyword', 'open-supplier', 'retry'])
const page = ref(1)
const pageSize = ref(20)
const query = computed({ get: () => props.keyword, set: value => emit('update:keyword', value) })
const exportError = ref('')
const exporting = ref(false)
const filtered = computed(() => {
  const term = props.keyword.trim().toLocaleLowerCase('zh-CN')
  return props.items.filter(row => matchesCatalog(row, props.filters, [row.status]) && (!term || [
    row.sku_code, row.item_name, row.spec, row.supplier_name, row.supplier_code,
  ].some(value => typeof value === 'string' && value.toLocaleLowerCase('zh-CN').includes(term))))
})
const pageCount = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize.value)))
const rows = computed(() => filtered.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const showCost = computed(() => filtered.value.some(row => Object.hasOwn(row, 'unit_cost')))
const stages = computed(() => isAdmin(props.user) ? [...POOLS.qualified.stages, ...POOLS.risk.stages] : STAGES)
const pageNumbers = computed(() => {
  const start = Math.max(1, Math.min(page.value - 2, pageCount.value - 4))
  return Array.from({ length: Math.min(5, pageCount.value) }, (_, index) => start + index)
})

watch(() => [props.keyword, props.filters, pageSize.value], () => { page.value = 1 }, { deep: true })
watch(pageCount, value => { if (page.value > value) page.value = value })

function reset() { query.value = ''; Object.assign(props.filters, emptyCatalogFilters()); page.value = 1 }
async function exportInventory() {
  if (!isLeadership(props.user) || exporting.value) return
  exporting.value = true
  exportError.value = ''
  try {
    const blob = await props.api.download('/suppliers/inventory/export', {
      ...props.filters, keyword: props.keyword.trim(),
    })
    saveDownload(blob, '供货与库存.csv')
  } catch (error) {
    if (error.name !== 'AbortError') exportError.value = error.message
  } finally { exporting.value = false }
}
function movePage(value) { if (!props.loading && value >= 1 && value <= pageCount.value) page.value = value }
function statusClass(status) { return status === '紧张预警' ? 'is-warning' : status === '暂停供货' ? 'is-danger' : 'is-normal' }
</script>

<template>
  <section class="panel ledger-panel" aria-labelledby="ledger-heading">
    <header class="panel-header ledger-heading">
      <div class="title-inline"><h2 id="ledger-heading">供货与库存台账</h2><span class="count-badge">{{ filtered.length }} 项</span></div>
      <div class="toolbar-actions">
        <button v-if="isLeadership(user)" type="button" class="btn btn-outline" :disabled="loading || exporting" @click="exportInventory">导出库存 CSV</button>
        <button type="button" class="btn btn-outline" :disabled="loading" @click="emit('retry')"><Icon name="refresh" :size="15" />刷新</button>
      </div>
    </header>
    <form class="filters ledger-filters" @submit.prevent="page = 1">
      <div class="search-field"><Icon name="search" :size="16" /><input v-model="query" type="search" aria-label="搜索库存" placeholder="搜索 SKU、品名或供应商" /></div>
      <CatalogFilters :filters="filters" :sub-categories="subCategories" :owners="owners" :stages="stages" />
      <button class="btn btn-outline" type="button" @click="reset">重置</button>
      <span class="ledger-record-count">共 {{ items.length }} 项供货记录</span>
    </form>
    <div v-if="exportError" class="error-banner ledger-error" role="alert">{{ exportError }}</div>
    <div v-if="error" class="error-banner ledger-error" role="alert"><span>{{ error }}</span><button type="button" class="btn btn-outline" @click="emit('retry')">重试</button></div>
    <div v-else class="table-wrap" :aria-busy="loading">
      <table class="data-table ledger-table" aria-label="库存台账">
        <thead><tr><th>SKU 编码</th><th>物料 / 服务</th><th>所属供应商</th><th class="numeric">可用库存</th><th class="numeric">起订量</th><th>交付时效</th><th>库存状态</th><th v-if="showCost" class="numeric">采购底价</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.id">
          <td class="mono sku-cell">{{ row.sku_code }}</td>
          <td><div class="ledger-item"><strong :title="row.item_name">{{ row.item_name }}</strong><span :title="row.spec">{{ row.spec || '—' }}</span></div></td>
          <td><button type="button" class="ledger-supplier" :title="row.supplier_name" @click="emit('open-supplier', row.supplier_id)"><strong>{{ row.supplier_name }}</strong><span class="mono">{{ row.supplier_code }}</span></button></td>
          <td class="numeric" :class="{ 'stock-tight': row.status === '紧张预警' }">{{ formatNumber(row.available_stock) }}</td>
          <td class="numeric">{{ formatNumber(row.moq) }}</td>
          <td class="timing-cell">
            <span class="timing-label">{{ catalogLabels(row.supplier_type).timing }}</span>
            <span v-if="catalogLabels(row.supplier_type).textTiming" class="timing-value" :title="row.completion_time_metric">{{ row.completion_time_metric || '—' }}</span>
            <span v-else class="timing-value numeric">{{ row.lead_time_days == null ? '—' : formatNumber(row.lead_time_days) + ' 天' }}</span>
          </td>
          <td><span class="ledger-status" :class="statusClass(row.status)"><i aria-hidden="true"></i>{{ row.status }}</span></td>
          <td v-if="showCost" class="numeric">{{ Object.hasOwn(row, 'unit_cost') ? formatMoney(row.unit_cost) : '—' }}</td>
        </tr></tbody>
      </table>
      <div v-if="!rows.length" class="empty-state" role="status"><Icon name="layers" :size="24" /><strong>{{ loading ? '加载中…' : '暂无匹配供货记录' }}</strong><button v-if="!loading && keyword" type="button" class="btn btn-outline" @click="reset">重置</button></div>
    </div>
    <footer class="pagination ledger-pagination">
      <span>共 <strong>{{ filtered.length }}</strong> 项<span class="pagination-sep">·</span>每页<select v-model.number="pageSize" aria-label="库存每页条数"><option v-for="size in [10, 20, 50, 100]" :key="size" :value="size">{{ size }} 条</option></select></span>
      <div class="page-controls"><button type="button" class="page-arrow" aria-label="库存上一页" :disabled="loading || page <= 1" @click="movePage(page - 1)"><Icon name="chevron" :size="15" class="rotate-180" /></button><button v-for="number in pageNumbers" :key="number" type="button" :class="['page-number', { active: page === number }]" :aria-label="`库存第 ${number} 页`" :aria-current="page === number ? 'page' : undefined" :disabled="loading" @click="movePage(number)">{{ number }}</button><span v-if="pageCount > 5" class="ledger-page-total">/ {{ pageCount }}</span><button type="button" class="page-arrow" aria-label="库存下一页" :disabled="loading || page >= pageCount" @click="movePage(page + 1)"><Icon name="chevron" :size="15" /></button></div>
    </footer>
  </section>
</template>

<style scoped>
.ledger-panel { min-width: 0; overflow: visible; }
.ledger-heading { min-height: 52px; }
.ledger-filters { padding-top: 0; padding-bottom: 12px; }
.ledger-filters .search-field { max-width: 360px; }
.ledger-record-count { margin-left: auto; color: var(--text-secondary); font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.ledger-error { margin: 0 16px 12px; }
.ledger-table { min-width: 960px; table-layout: fixed; }
.ledger-table th:nth-child(1) { width: 116px; }
.ledger-table th:nth-child(2) { width: 145px; }
.ledger-table th:nth-child(3) { width: 190px; }
.ledger-table th:nth-child(6) { width: 156px; }
.timing-label { display: block; color: var(--text-secondary); font-size: 12px; line-height: 14px; }
.timing-cell .timing-value { display: block; white-space: normal; overflow-wrap: anywhere; line-height: 16px; }
.timing-cell .timing-value.numeric { text-align: left; }
.ledger-table td { height: 44px; overflow-wrap: anywhere; padding-top: 6px; padding-bottom: 6px; }
.ledger-table .numeric { text-align: right; font-variant-numeric: tabular-nums; }
.sku-cell { font-size: 12px; color: var(--text-secondary); overflow-wrap: anywhere; }
.ledger-item, .ledger-supplier { display: grid; gap: 0; min-width: 0; max-width: 280px; text-align: left; line-height: 16px; }
.ledger-item strong, .ledger-supplier strong { color: var(--text-primary); font-size: 13px; font-weight: 500; overflow-wrap: anywhere; }
.ledger-item > span, .ledger-supplier > span { font-size: 12px; color: var(--text-muted); line-height: 14px; overflow-wrap: anywhere; }
.ledger-supplier { border: 0; background: transparent; padding: 0; width: 100%; }
.ledger-supplier:hover strong { color: var(--primary); }
.ledger-status { display: inline-flex; align-items: center; gap: 6px; color: var(--text-secondary); white-space: nowrap; font-size: 12px; }
.ledger-status i { width: 6px; height: 6px; border-radius: 50%; background: var(--success); }
.ledger-status.is-warning, .stock-tight { color: var(--warning); }.ledger-status.is-warning i { background: var(--warning); }
.ledger-status.is-danger { color: var(--danger); }.ledger-status.is-danger i { background: var(--danger); }
.ledger-page-total { color: var(--text-muted); font-size: 12px; padding-inline: 3px; font-variant-numeric: tabular-nums; }
@media (max-width: 760px) { .ledger-record-count { width: 100%; margin-left: 0; }.ledger-filters .search-field { max-width: none; }.ledger-heading { padding-inline: 12px; } }
</style>
