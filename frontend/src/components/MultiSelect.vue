<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import Icon from './Icon.vue'

const props = defineProps({
  label: String,
  placeholder: String,
  options: { type: Array, default: () => [] },
  groups: { type: Array, default: null },
  multiple: { type: Boolean, default: true },
})
const selected = defineModel({ type: Array, required: true })
const root = ref(null)
const button = ref(null)
const panel = ref(null)
const open = ref(false)
const placement = ref({})
const panelId = useId()

function normalizeOption(item) {
  return typeof item === 'string' ? { value: item, label: item } : item
}

const normalizedGroups = computed(() => {
  if (!Array.isArray(props.groups) || !props.groups.length) return []
  return props.groups
    .map(group => ({
      key: group.key ?? group.label,
      label: group.label,
      options: (group.options || []).map(normalizeOption),
    }))
    .filter(group => group.options.length > 0)
})

const showGroupHeaders = computed(() => normalizedGroups.value.length > 1)

const flatOptions = computed(() => {
  if (normalizedGroups.value.length) {
    return normalizedGroups.value.flatMap(group => group.options)
  }
  return (props.options || []).map(normalizeOption)
})

const selectedLabels = computed(() => {
  const seen = new Set()
  const labels = []
  for (const item of flatOptions.value) {
    if (selected.value.includes(item.value) && !seen.has(item.value)) {
      seen.add(item.value)
      labels.push(item.label)
    }
  }
  return labels
})

const triggerText = computed(() => {
  if (selectedLabels.value.length === 1) return selectedLabels.value[0]
  if (selectedLabels.value.length > 1) return `${props.placeholder} (${selectedLabels.value.length})`
  return props.placeholder
})

function update(value, checked) {
  if (!props.multiple) {
    selected.value = checked ? [value] : []
    closePanel()
  } else {
    selected.value = checked
      ? (selected.value.includes(value) ? selected.value : [...selected.value, value])
      : selected.value.filter(entry => entry !== value)
  }
}

function dismiss(event) {
  if (!root.value?.contains(event.target)) open.value = false
}

function close(event) {
  if (!open.value) return
  event.stopPropagation()
  closePanel()
}

function closePanel() {
  open.value = false
  button.value?.focus()
}

function alignPanel() {
  if (!panel.value || !root.value) return
  const anchor = root.value.getBoundingClientRect()
  const scrollport = root.value.closest('.modal, .modal-body, .drawer-body')?.getBoundingClientRect()
  const top = Math.max(scrollport?.top ?? 0, 0) + 8
  const bottom = Math.min(scrollport?.bottom ?? window.innerHeight, window.innerHeight) - 8
  if (anchor.bottom < top || anchor.top > bottom) {
    open.value = false
    return
  }
  const below = bottom - anchor.bottom - 4
  const above = anchor.top - top - 4
  const preferredHeight = Math.min(panel.value.scrollHeight + 2, 285)
  const opensUp = below < preferredHeight && above > below
  const width = panel.value.offsetWidth
  placement.value = {
    left: Math.max(8 - anchor.left, Math.min(0, document.documentElement.clientWidth - 8 - anchor.left - width)) + 'px',
    maxHeight: Math.max(0, Math.min(preferredHeight, opensUp ? above : below)) + 'px',
    top: opensUp ? 'auto' : 'calc(100% + 4px)',
    bottom: opensUp ? 'calc(100% + 4px)' : 'auto',
  }
}

async function toggle() {
  open.value = !open.value
  if (open.value) {
    placement.value = {}
    await nextTick()
    alignPanel()
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', dismiss)
  window.addEventListener('resize', alignPanel)
  window.addEventListener('scroll', alignPanel, true)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', dismiss)
  window.removeEventListener('resize', alignPanel)
  window.removeEventListener('scroll', alignPanel, true)
})
</script>

<template>
  <div ref="root" class="multi-select" @keydown.esc="close">
    <button
      ref="button"
      type="button"
      class="btn btn-outline multi-trigger"
      :class="{ 'has-value': selected.length > 0 }"
      :aria-label="label || placeholder"
      :aria-expanded="open"
      :aria-controls="panelId"
      :title="selectedLabels.join('、') || placeholder"
      @click="toggle"
    >
      <span>{{ triggerText }}</span>
      <Icon name="down" :size="14" />
    </button>
    <div
      v-if="open"
      :id="panelId"
      ref="panel"
      class="multi-options"
      :style="placement"
      role="group"
      :aria-label="label || `${placeholder}选项`"
    >
      <template v-if="showGroupHeaders">
        <div v-for="(group, index) in normalizedGroups" :key="group.key" class="multi-group" :class="{ 'with-divider': index > 0 }">
          <div class="multi-group-title" role="presentation">{{ group.label }}</div>
          <label v-for="option in group.options" :key="`${group.key}:${option.value}`">
            <input
              type="checkbox"
              :checked="selected.includes(option.value)"
              @change="update(option.value, $event.target.checked)"
            />
            <span>{{ option.label }}</span>
          </label>
        </div>
      </template>
      <template v-else>
        <label v-for="option in flatOptions" :key="option.value">
          <input
            type="checkbox"
            :checked="selected.includes(option.value)"
            @change="update(option.value, $event.target.checked)"
          />
          <span>{{ option.label }}</span>
        </label>
      </template>
      <div class="multi-footer">
        <button type="button" :disabled="!selected.length" @click="selected = []">清空</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.multi-select { position: relative; min-width: 108px; }
.multi-trigger {
  width: 100%;
  justify-content: space-between;
  gap: 6px;
  height: var(--control-height, 32px);
  min-height: var(--control-height, 32px);
  padding: 4px 9px;
  border-color: var(--control-border);
  border-radius: var(--control-radius);
  font-size: 13px;
  font-weight: 400;
  color: var(--text);
  background: var(--surface);
}
.multi-trigger.has-value {
  border-color: var(--primary);
  background: var(--selected);
  color: var(--primary);
  font-weight: 500;
}
.multi-trigger:hover:not(:disabled) { border-color: var(--primary); }
.multi-trigger:focus-visible:not(:disabled) { border-color: var(--primary); outline: 2px solid var(--selected); outline-offset: 0; }
.multi-trigger span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.multi-trigger svg { flex: none; color: var(--text-muted); }
.multi-trigger.has-value svg { color: var(--primary); }
.multi-options {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  min-width: max(100%, 176px);
  max-height: 285px;
  overflow: auto;
  overscroll-behavior: contain;
  z-index: 12;
  background: var(--surface);
  border: 1px solid var(--control-border);
  border-radius: var(--radius);
  padding: 4px 0;
  box-shadow: 0 4px 14px rgb(17 24 39 / 10%);
}
.multi-group.with-divider {
  margin-top: 4px;
  padding-top: 4px;
  border-top: 1px solid var(--border);
}
.multi-group-title {
  padding: 4px 12px 2px;
  font-size: 11px;
  font-weight: 600;
  line-height: 18px;
  color: var(--group-heading, #8C82A0);
  user-select: none;
  pointer-events: none;
}
.multi-options label {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  min-height: 32px;
  padding: 5px 12px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 400;
  line-height: 20px;
}
.multi-options label:is(:hover, :focus-within) { background: var(--row-hover); }
.multi-options input[type="checkbox"] {
  width: 15px;
  height: 15px;
  min-width: 15px;
  min-height: 15px;
  flex: 0 0 auto;
  margin: 0;
  padding: 0;
  accent-color: var(--primary);
}
.multi-options label span { min-width: 0; overflow-wrap: anywhere; }
.multi-footer { padding: 4px 8px 2px; border-top: 1px solid var(--border); display: flex; justify-content: flex-end; }
.multi-footer button { border: 0; border-radius: var(--control-radius); background: none; color: var(--primary); font-size: 12px; padding: 3px 8px; }
.multi-footer button:hover:not(:disabled) { background: var(--row-hover); }
</style>
