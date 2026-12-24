<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import Icon from './Icon.vue'
import { TYPES, canAudit, isAdmin } from '../lib/domain.js'

const props = defineProps({
  user: { type: Object, default: null },
  current: { type: Object, default: () => ({ view: 'overview' }) },
  counts: { type: Object, default: () => ({}) },
  collapsed: Boolean,
})
const emit = defineEmits(['navigate', 'toggle-collapse'])
const expanded = reactive({ suppliers: true })
const flyout = ref(null)
const flyoutElement = ref(null)
const flyoutTop = ref(0)
let flyoutTrigger = null

const groups = computed(() => {
  const entries = []
  if (props.user && !isAdmin(props.user)) {
    entries.push({
      title: '工作台', key: 'workbench', entries: [
        { key: 'overview', label: '供应总览', icon: 'grid', target: { view: 'overview' } },
        { key: 'qualification', label: '资质预警', icon: 'shield', count: 'qualification', warning: true, target: { view: 'suppliers', qualification_status: 'alert' } },
        { key: 'lowStock', label: '低库存预警', icon: 'alert', count: 'lowStock', warning: true, target: { view: 'inventory', low_stock: true } },
        { key: 'overdue', label: '逾期跟进', icon: 'clock', count: 'overdue', target: { view: 'suppliers', overdue: true } },
      ],
    }, {
      title: '供应资源', key: 'resources', entries: [
        { key: 'suppliers', label: '供应商名录', icon: 'box', children: [
          { key: 'all', label: '全部供应商', count: 'total', target: { view: 'suppliers' } },
          ...TYPES.map(type => ({ key: type, label: type, target: { view: 'suppliers', supplier_type: type } })),
        ] },
        { key: 'inventory', label: '供货与库存台账', icon: 'layers', target: { view: 'inventory' } },
      ],
    })
  }
  if (canAudit(props.user)) entries.push({
    title: '系统与合规', key: 'compliance', entries: [
      { key: 'audit', label: '审计日志', icon: 'audit', target: { view: 'audit' } },
    ],
  })
  return entries
})

const supplierContext = computed(() => {
  const current = props.current
  if (current.view !== 'suppliers') return ''
  if (current.qualification_status === 'alert') return 'qualification'
  if (current.overdue) return 'overdue'
  return 'suppliers'
})

function selected(entry, parent) {
  const current = props.current
  if (parent === 'suppliers') return supplierContext.value === 'suppliers'
    && (entry.key === 'all' ? !current.supplier_type : current.supplier_type === entry.key)
  if (entry.key === 'overview' || entry.key === 'audit') return current.view === entry.key
  if (entry.key === 'qualification' || entry.key === 'overdue') return supplierContext.value === entry.key
  if (entry.key === 'lowStock') return current.view === 'inventory' && Boolean(current.low_stock)
  if (entry.key === 'inventory') return current.view === 'inventory' && !current.low_stock
  if (entry.children) return supplierContext.value === entry.key
  return false
}

function displayCount(key) {
  const count = props.counts[key]
  return typeof count === 'number' && Number.isFinite(count) ? count.toLocaleString('zh-CN') : '—'
}
function hasWarning(entry) {
  return entry.warning && Number(props.counts[entry.count]) > 0
}
function navigate(entry) {
  closeFlyout()
  emit('navigate', { ...entry.target })
}
function closeFlyout(restoreFocus = false) {
  flyout.value = null
  if (restoreFocus && flyoutTrigger?.isConnected) flyoutTrigger.focus()
  flyoutTrigger = null
}
async function toggleTree(entry, event) {
  if (!props.collapsed) {
    expanded[entry.key] = !expanded[entry.key]
    return
  }
  if (flyout.value?.key === entry.key) { closeFlyout(); return }
  flyoutTrigger = event.currentTarget
  const position = event.currentTarget.getBoundingClientRect()
  const expectedHeight = 40 + entry.children.length * 34 + 12
  flyoutTop.value = Math.max(8, Math.min(position.top, window.innerHeight - expectedHeight - 8))
  flyout.value = entry
  await nextTick()
  flyoutElement.value?.querySelector('button')?.focus()
}
function dismissOnOutside(event) {
  if (flyout.value && !flyoutElement.value?.contains(event.target) && !flyoutTrigger?.contains(event.target)) closeFlyout()
}
function dismissOnEscape(event) {
  if (event.key === 'Escape' && flyout.value) { event.preventDefault(); closeFlyout(true) }
}
function moveFlyout(event) {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const buttons = [...flyoutElement.value.querySelectorAll('button')]
  if (!buttons.length) return
  event.preventDefault()
  const index = buttons.indexOf(document.activeElement)
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
    : (index + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length
  buttons[next].focus()
}

watch(() => [props.collapsed, props.user?.id], () => closeFlyout())
watch(() => props.current, () => closeFlyout(), { deep: true })
onMounted(() => { document.addEventListener('pointerdown', dismissOnOutside); document.addEventListener('keydown', dismissOnEscape) })
onBeforeUnmount(() => { document.removeEventListener('pointerdown', dismissOnOutside); document.removeEventListener('keydown', dismissOnEscape) })
</script>

<template>
  <aside :class="['sidebar', { 'is-collapsed': collapsed }]" aria-label="供应商管理导航">
    <a class="brand" href="#" aria-label="TsingWin 供应商管理首页" :title="collapsed ? 'TsingWin · 供应商管理' : undefined" @click.prevent="emit('navigate', { view: isAdmin(user) ? 'audit' : 'overview' })">
      <Icon name="box" :size="22" />
      <span class="brand-name">TsingWin</span><span class="brand-module">供应商管理</span>
    </a>
    <nav class="main-nav" aria-label="主导航">
      <section v-for="group in groups" :key="group.key" class="nav-group" :aria-label="group.title">
        <h2 class="group-heading">{{ group.title }}</h2>
        <template v-for="entry in group.entries" :key="entry.key">
          <div v-if="entry.children" class="nav-tree">
            <button :class="['nav-item', 'tree-parent', { active: selected(entry) }]" type="button" :aria-label="entry.label" :aria-expanded="collapsed ? flyout?.key === entry.key : expanded[entry.key]" :aria-controls="collapsed ? 'sidebar-flyout' : `nav-tree-${entry.key}`" :aria-haspopup="collapsed ? 'menu' : undefined" :title="collapsed ? entry.label : undefined" @click="toggleTree(entry, $event)">
              <Icon :name="entry.icon" :size="17" /><span class="nav-label">{{ entry.label }}</span><Icon name="chevron" :size="14" :class="['tree-chevron', { expanded: !collapsed && expanded[entry.key] }]" />
            </button>
            <div v-if="!collapsed && expanded[entry.key]" :id="`nav-tree-${entry.key}`" class="nav-children">
              <button v-for="child in entry.children" :key="child.key" :class="['nav-item', 'nav-child', { active: selected(child, entry.key) }]" :aria-label="child.label" :aria-current="selected(child, entry.key) ? 'page' : undefined" type="button" @click="navigate(child)">
                <span class="nav-label">{{ child.label }}</span><span v-if="child.count" class="nav-count">{{ displayCount(child.count) }}</span>
              </button>
            </div>
          </div>
          <button v-else :class="['nav-item', { active: selected(entry) }]" :aria-current="selected(entry) ? 'page' : undefined" :title="collapsed ? `${entry.label}${entry.count ? ` · ${displayCount(entry.count)}` : ''}` : undefined" :aria-label="entry.label" type="button" @click="navigate(entry)">
            <Icon :name="entry.icon" :size="17" /><span class="nav-label">{{ entry.label }}</span><span v-if="entry.count" :class="['nav-count', { warning: hasWarning(entry), 'collapsed-count': collapsed }]">{{ displayCount(entry.count) }}</span>
          </button>
        </template>
      </section>
    </nav>
    <div class="sidebar-footer"><button class="collapse-button" type="button" :aria-label="collapsed ? '展开侧边栏' : '收起侧边栏'" :title="collapsed ? '展开侧边栏' : undefined" @click="emit('toggle-collapse')"><Icon name="chevron" :size="17" :class="{ 'collapse-icon': !collapsed }" /><span>{{ collapsed ? '展开' : '收起侧边栏' }}</span></button></div>
  </aside>
  <Teleport to="body">
    <div v-if="flyout && collapsed" id="sidebar-flyout" ref="flyoutElement" class="nav-flyout" role="menu" :aria-label="flyout.label" :style="{ top: `${flyoutTop}px` }" @keydown="moveFlyout">
      <div class="flyout-heading">{{ flyout.label }}</div>
      <button v-for="child in flyout.children" :key="child.key" :class="['nav-item', { active: selected(child, flyout.key) }]" :aria-label="child.label" role="menuitem" type="button" @click="navigate(child)"><span>{{ child.label }}</span><span v-if="child.count" class="nav-count">{{ displayCount(child.count) }}</span></button>
    </div>
  </Teleport>
</template>

<style scoped>
.sidebar { width: 234px; height: 100dvh; position: fixed; inset: 0 auto 0 0; z-index: 20; display: flex; flex-direction: column; background: var(--surface); border-right: 1px solid var(--border); }
.brand { height: 52px; min-height: 52px; padding: 0 14px; display: flex; align-items: center; gap: 8px; text-decoration: none; color: var(--primary); white-space: nowrap; background: var(--surface-secondary); border-bottom: 1px solid var(--border); }
.brand svg { flex-shrink: 0; }
.brand-name { font-size: 18px; font-weight: 750; }
.brand-module { padding-left: 8px; border-left: 1px solid var(--control-border); font-size: 12px; font-weight: 500; color: var(--text-secondary); }
.main-nav { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; display: block; padding: 14px 10px 12px; scrollbar-width: thin; }
.nav-group + .nav-group { margin-top: 16px; }
.group-heading { margin: 0 0 5px; padding: 0 12px; font-size: 12px; line-height: 20px; color: var(--group-heading); font-weight: 400; }
.nav-item { display: flex; align-items: center; gap: 9px; width: 100%; height: 34px; min-height: 34px; padding: 0 12px; border: 0; border-radius: var(--control-radius); background: transparent; color: var(--text); text-align: left; font-size: 13px; font-weight: 400; white-space: nowrap; }
.nav-item svg { flex-shrink: 0; color: var(--text-secondary); }
.nav-item:hover { background: var(--row-hover); color: var(--primary); }
.nav-item.active { color: var(--primary); background: var(--selected); font-weight: 600; }
.nav-item.active > svg { color: var(--primary); }
.nav-item[aria-current='page']:not(.nav-child) { color: var(--surface); background: var(--primary); }
.nav-item[aria-current='page']:not(.nav-child):hover { background: var(--primary-hover); }
.nav-item[aria-current='page']:not(.nav-child):active { background: var(--primary-pressed); }
.nav-item[aria-current='page']:not(.nav-child) > svg { color: inherit; }
.nav-label { overflow: hidden; text-overflow: ellipsis; }
.nav-count { margin-left: auto; color: var(--text-secondary); font-size: 12px; font-weight: 400; font-variant-numeric: tabular-nums; }
.nav-count.warning { color: var(--warning); }
.nav-item.active .nav-count { color: inherit; }
.tree-chevron { margin-left: auto; transition: transform 120ms; }
.tree-chevron.expanded { transform: rotate(90deg); }
.nav-children { position: relative; margin: 2px 0 3px 20px; padding-left: 5px; }
.nav-children::before { content: ''; position: absolute; left: 0; top: 3px; bottom: 3px; width: 1px; background: var(--border); }
.nav-child { padding-left: 14px; font-size: 13px; }
.sidebar-footer { flex-shrink: 0; border-top: 1px solid var(--border); padding: 8px 10px; background: var(--surface); }
.collapse-button { height: 34px; width: 100%; display: flex; gap: 9px; align-items: center; padding: 0 12px; border: 0; border-radius: 6px; color: var(--text-secondary); background: transparent; font-size: 12px; }
.collapse-button:hover { background: var(--surface-secondary); color: var(--text-primary); }
.collapse-icon { transform: rotate(180deg); }
.is-collapsed { width: 60px; }
.is-collapsed .brand { padding: 0; justify-content: center; }
.is-collapsed .brand > span, .is-collapsed .group-heading, .is-collapsed .nav-label, .is-collapsed .tree-chevron, .is-collapsed .collapse-button > span { display: none; }
.is-collapsed .main-nav { padding-inline: 8px; }
.is-collapsed .nav-group + .nav-group { padding-top: 12px; margin-top: 12px; border-top: 1px solid var(--border); }
.is-collapsed .nav-item { position: relative; justify-content: center; padding: 0; height: 36px; }
.is-collapsed .nav-count { position: absolute; right: 0; top: 0; min-width: 12px; padding: 0 2px; color: var(--text-secondary); background: var(--surface); font-size: 12px; line-height: 14px; border-radius: 6px; }
.is-collapsed .nav-count.warning { color: var(--warning); }
.is-collapsed .nav-item[aria-current='page'] .nav-count { background: var(--primary); color: var(--surface); }
.is-collapsed .sidebar-footer { padding: 8px; }
.is-collapsed .collapse-button { justify-content: center; padding: 0; }
.nav-flyout { position: fixed; left: 64px; z-index: 30; width: 190px; padding: 6px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
.flyout-heading { padding: 4px 10px 7px; font-size: 12px; line-height: 18px; color: var(--text-secondary); }
.nav-flyout .nav-item { height: 34px; padding-inline: 10px; }
@media (prefers-reduced-motion: reduce) { .tree-chevron { transition: none; } }
</style>
