<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import OverlayPanel from './OverlayPanel.vue'

const props = defineProps({
  api: { type: Object, required: true },
})
const emit = defineEmits(['close', 'updated'])

const items = ref([])
const categories = ref([])
const filterParent = ref('')
const loading = ref(false)
const error = ref('')
const notice = ref('')
const busyKey = ref('')
const migratingKey = ref('')
const targetCode = ref('')
let requestVersion = 0
let disposed = false

onBeforeUnmount(() => { disposed = true; requestVersion += 1 })

const parentChoices = computed(() => {
  const map = new Map()
  for (const item of items.value) {
    if (!map.has(item.parent_code)) map.set(item.parent_code, item.parent_name || item.parent_code)
  }
  return [...map.entries()].map(([code, name]) => ({ code, name }))
})

const visibleItems = computed(() => {
  if (!filterParent.value) return items.value
  return items.value.filter(item => item.parent_code === filterParent.value)
})

function rowKey(row) {
  return `${row.source}:${row.parent_code}:${row.code}`
}

function enabledPresetsFor(parentCode) {
  return items.value.filter(item => item.source === 'preset' && item.enabled && item.parent_code === parentCode)
}

async function load() {
  const version = ++requestVersion
  loading.value = true
  error.value = ''
  try {
    const data = await props.api.get('/admin/sub-categories')
    if (disposed || version !== requestVersion) return
    items.value = Array.isArray(data?.items) ? data.items : []
    categories.value = Array.isArray(data?.categories) ? data.categories : []
    if (filterParent.value && !parentChoices.value.some(choice => choice.code === filterParent.value)) {
      filterParent.value = ''
    }
  } catch (cause) {
    if (disposed || version !== requestVersion) return
    error.value = cause?.message || '二级分类列表加载失败，请重试'
  } finally {
    if (!disposed && version === requestVersion) loading.value = false
  }
}

async function togglePreset(row) {
  const key = rowKey(row)
  if (busyKey.value) return
  busyKey.value = key
  error.value = ''
  notice.value = ''
  try {
    const nextEnabled = !row.enabled
    await props.api.patch(`/admin/sub-categories/${encodeURIComponent(row.code)}/status`, { enabled: nextEnabled })
    if (disposed) return
    const msg = `已${nextEnabled ? '启用' : '停用'}预设二级分类「${row.name}」`
    notice.value = msg
    await load()
    emit('updated', msg)
  } catch (cause) {
    if (!disposed) error.value = cause?.message || '状态切换失败，请重试'
  } finally {
    if (!disposed) busyKey.value = ''
  }
}

function startMigrate(row) {
  const targets = enabledPresetsFor(row.parent_code)
  if (!targets.length) return
  migratingKey.value = rowKey(row)
  targetCode.value = targets[0].code
  error.value = ''
}

function cancelMigrate() {
  migratingKey.value = ''
  targetCode.value = ''
}

async function confirmMigrate(row) {
  const key = rowKey(row)
  if (busyKey.value || !targetCode.value) return
  busyKey.value = key
  error.value = ''
  notice.value = ''
  try {
    const result = await props.api.post('/admin/sub-categories/migrate', {
      parent_code: row.parent_code,
      source_code: row.code,
      target_code: targetCode.value,
    })
    if (disposed) return
    const targetName = enabledPresetsFor(row.parent_code).find(item => item.code === targetCode.value)?.name || targetCode.value
    const msg = `已将 ${result.affected_count} 家供应商的「${row.name}」迁移至「${targetName}」并清理原自定义项`
    migratingKey.value = ''
    targetCode.value = ''
    notice.value = msg
    await load()
    emit('updated', msg)
  } catch (cause) {
    if (!disposed) error.value = cause?.message || '迁移失败，请重试'
  } finally {
    if (!disposed) busyKey.value = ''
  }
}

watch(() => props.api, load, { immediate: true })
</script>

<template>
  <OverlayPanel title="二级分类管理" :wide="true" :close-disabled="Boolean(busyKey)" @close="emit('close')">
    <template #subtitle>
      <p class="manager-subtitle">预设项仅支持启用/停用（不物理删除）；自定义项有引用时须先迁移至同大类启用预设后自动清理。</p>
    </template>
    <div class="modal-body manager-body">
      <div class="manager-toolbar">
        <label v-if="parentChoices.length > 1" class="manager-filter">
          <span>所属大类</span>
          <select v-model="filterParent" aria-label="按所属大类筛选">
            <option value="">全部大类</option>
            <option v-for="choice in parentChoices" :key="choice.code" :value="choice.code">{{ choice.name }}</option>
          </select>
        </label>
        <span class="manager-summary">共 {{ visibleItems.length }} 项 · 统计范围覆盖全库所有池子与阶段</span>
        <button type="button" class="btn btn-outline btn-sm" :disabled="loading || Boolean(busyKey)" @click="load">刷新</button>
      </div>

      <div v-if="error" class="notice notice-error manager-notice" role="alert">{{ error }}</div>
      <div v-if="notice" class="notice notice-success manager-notice" role="status">{{ notice }}</div>

      <div v-if="loading && !items.length" class="empty-state manager-empty" role="status">正在加载二级分类…</div>
      <div v-else-if="!visibleItems.length" class="empty-state manager-empty">暂无二级分类数据</div>
      <div v-else class="table-wrap manager-table-wrap">
        <table class="data-table manager-table">
          <thead>
            <tr>
              <th class="col-name">二级分类</th>
              <th class="nowrap">所属大类</th>
              <th class="nowrap">来源</th>
              <th class="nowrap">状态</th>
              <th class="align-right nowrap">全库引用</th>
              <th class="align-right nowrap">操作</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="row in visibleItems" :key="rowKey(row)">
              <tr :class="{ 'is-disabled-row': row.source === 'preset' && !row.enabled }">
                <td class="col-name"><strong>{{ row.name }}</strong></td>
                <td class="nowrap">{{ row.parent_name || row.parent_code }}</td>
                <td class="nowrap">
                  <span class="badge" :class="row.source === 'preset' ? 'badge-preset' : 'badge-custom'">
                    {{ row.source === 'preset' ? '预设' : '自定义' }}
                  </span>
                </td>
                <td class="nowrap">
                  <span v-if="row.source === 'preset'" class="status-pill" :class="row.enabled ? 'is-enabled' : 'is-disabled'">
                    {{ row.enabled ? '启用中' : '已停用' }}
                  </span>
                  <span v-else class="status-pill is-enabled">使用中</span>
                </td>
                <td class="align-right numeric nowrap">{{ row.reference_count }} 家</td>
                <td class="align-right nowrap">
                  <div class="row-actions">
                    <button
                      v-if="row.source === 'preset'"
                      type="button"
                      class="action-btn"
                      :class="row.enabled ? 'action-disable' : 'action-enable'"
                      :disabled="Boolean(busyKey)"
                      @click="togglePreset(row)"
                    >
                      {{ busyKey === rowKey(row) ? '处理中…' : row.enabled ? '停用' : '启用' }}
                    </button>
                    <template v-else-if="row.reference_count > 0">
                      <button
                        type="button"
                        class="action-btn action-migrate"
                        :disabled="Boolean(busyKey) || !enabledPresetsFor(row.parent_code).length"
                        :title="enabledPresetsFor(row.parent_code).length ? '将该自定义分类批量迁移到同大类启用预设并清理' : '同大类下暂无启用中的预设可迁移'"
                        @click="migratingKey === rowKey(row) ? cancelMigrate() : startMigrate(row)"
                      >
                        {{ migratingKey === rowKey(row) ? '收起迁移' : '迁移并清理' }}
                      </button>
                    </template>
                    <span v-else class="muted-text">无引用</span>
                  </div>
                </td>
              </tr>
              <tr v-if="migratingKey === rowKey(row)" class="migrate-row">
                <td colspan="6">
                  <div class="migrate-bar">
                    <span class="migrate-label">将 {{ row.reference_count }} 家引用「{{ row.name }}」的供应商批量迁移至：</span>
                    <select v-model="targetCode" aria-label="迁移目标预设分类" :disabled="Boolean(busyKey)">
                      <option v-for="preset in enabledPresetsFor(row.parent_code)" :key="preset.code" :value="preset.code">
                        {{ preset.name }}
                      </option>
                    </select>
                    <button type="button" class="btn btn-primary btn-sm" :disabled="!targetCode || Boolean(busyKey)" @click="confirmMigrate(row)">
                      {{ busyKey === rowKey(row) ? '迁移中…' : '确认迁移并清理' }}
                    </button>
                    <button type="button" class="btn btn-ghost btn-sm" :disabled="Boolean(busyKey)" @click="cancelMigrate">取消</button>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </div>
    <footer class="modal-footer">
      <button type="button" class="btn btn-outline" :disabled="Boolean(busyKey)" @click="emit('close')">关闭</button>
    </footer>
  </OverlayPanel>
</template>

<style scoped>
.manager-subtitle { margin: 4px 0 0; font-size: 12px; color: var(--text-secondary, #6B7280); line-height: 1.5; }
.manager-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1 1 auto;
  width: 100%;
  min-width: 0;
  max-width: 100%;
  min-height: 0;
  box-sizing: border-box;
  overflow-x: hidden;
  overflow-y: auto;
  background: var(--surface, #fff);
}
.manager-toolbar {
  display: flex;
  align-items: center;
  gap: 10px 12px;
  flex-wrap: wrap;
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
}
.manager-filter { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-secondary, #6B7280); flex-shrink: 0; }
.manager-filter select { border: 1px solid var(--control-border, #E2DCEB); border-radius: var(--control-radius, 6px); padding: 4px 8px; font: inherit; font-size: 12px; color: var(--text, #374151); background: var(--surface, #fff); }
.manager-summary { margin-right: auto; min-width: 0; font-size: 12px; color: var(--text-secondary, #6B7280); }
.manager-notice { margin-bottom: 0; width: 100%; max-width: 100%; box-sizing: border-box; overflow-wrap: anywhere; }
.manager-empty { min-height: 160px; }
.manager-table-wrap {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  box-sizing: border-box;
  border: 1px solid var(--border, #EAE6F2);
  border-radius: var(--control-radius, 6px);
  max-height: min(52vh, 420px);
  overflow-x: auto;
  overflow-y: auto;
  background: var(--surface, #fff);
}
.manager-table { width: 100%; min-width: 620px; border-collapse: collapse; }
.manager-table thead th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--surface-secondary, #FAF8FC);
  box-shadow: inset 0 -1px 0 var(--border, #EAE6F2);
}
.manager-table th, .manager-table td { padding: 9px 12px; vertical-align: middle; }
.col-name { min-width: 120px; }
.nowrap { white-space: nowrap; }
.is-disabled-row td { color: var(--text-muted, #9CA3AF); }
.badge-preset { background: var(--primary-soft, #F3E8FF); color: var(--primary, #6A1B9A); border-color: var(--primary-border, #E9D5FF); }
.badge-custom { background: #FEF3C7; color: #92400E; border-color: #FDE68A; }
.status-pill { display: inline-flex; align-items: center; font-size: 12px; font-weight: 500; white-space: nowrap; }
.status-pill.is-enabled { color: #059669; }
.status-pill.is-disabled { color: var(--text-muted, #9CA3AF); }
.row-actions { display: inline-flex; align-items: center; justify-content: flex-end; gap: 6px; }
.action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px 10px;
  min-height: 26px;
  border-radius: var(--control-radius, 6px);
  border: 1px solid transparent;
  background: transparent;
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.3;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color .14s ease, border-color .14s ease, color .14s ease;
}
.action-btn:disabled { opacity: .45; cursor: not-allowed; }
.action-disable { color: var(--text-secondary, #4B5563); border-color: var(--control-border, #E2DCEB); background: var(--surface, #fff); }
.action-disable:hover:not(:disabled) { color: var(--danger, #DC2626); border-color: #FECACA; background: #FEF2F2; }
.action-enable { color: var(--primary, #6A1B9A); border-color: var(--primary-border, #E9D5FF); background: var(--primary-soft, #F3E8FF); }
.action-enable:hover:not(:disabled) { background: #E9D5FF; }
.action-migrate { color: var(--primary, #6A1B9A); border-color: var(--primary-border, #E9D5FF); background: var(--primary-soft, #F3E8FF); }
.action-migrate:hover:not(:disabled) { background: #E9D5FF; border-color: #D8B4FE; }
.migrate-row > td { background: var(--row-hover, #FAF5FF); padding: 10px 12px; }
.migrate-bar { display: flex; align-items: center; gap: 8px 10px; flex-wrap: wrap; font-size: 12px; color: var(--text, #374151); }
.migrate-label { font-weight: 500; }
.migrate-bar select { border: 1px solid var(--control-border, #E2DCEB); border-radius: var(--control-radius, 6px); padding: 5px 10px; font: inherit; font-size: 12px; color: var(--text, #374151); background: var(--surface, #fff); min-width: 140px; }
.btn-sm { padding: 4px 10px; min-height: 28px; font-size: 12px; flex-shrink: 0; }
.notice-success { background: #ECFDF5; color: #065F46; border: 1px solid #A7F3D0; border-radius: var(--control-radius, 6px); padding: 8px 12px; font-size: 12px; }
</style>
