<script setup>
import { onMounted, onUnmounted, ref } from 'vue'

defineProps({ label: String, placeholder: String, options: Array })
const selected = defineModel({ type: Array, required: true })
const dropdown = ref(null)
const panel = ref(null)

function positionPanel() {
  if (!dropdown.value?.open || !panel.value) return
  const anchor = dropdown.value.getBoundingClientRect()
  const width = document.documentElement.clientWidth
  const inset = 8
  const gap = 4
  const panelWidth = Math.max(anchor.width, Math.min(220, width - inset * 2))
  const left = Math.max(inset, Math.min(anchor.left, width - inset - panelWidth))
  const below = window.innerHeight - anchor.bottom - gap - inset
  const above = anchor.top - gap - inset
  const openUp = below < Math.min(270, panel.value.scrollHeight) && above > below
  Object.assign(panel.value.style, {
    width: `${panelWidth}px`,
    left: `${left - anchor.left}px`,
    maxHeight: `${Math.max(0, Math.min(270, openUp ? above : below))}px`,
    top: openUp ? 'auto' : 'calc(100% + 4px)',
    bottom: openUp ? 'calc(100% + 4px)' : 'auto',
  })
}

function close() { dropdown.value?.removeAttribute('open') }
function dismiss(event) { if (!dropdown.value?.contains(event.target)) close() }
function escape() { close(); dropdown.value?.querySelector('summary').focus() }
onMounted(() => {
  document.addEventListener('pointerdown', dismiss)
  window.addEventListener('resize', positionPanel)
  window.addEventListener('scroll', positionPanel, { passive: true })
})
onUnmounted(() => {
  document.removeEventListener('pointerdown', dismiss)
  window.removeEventListener('resize', positionPanel)
  window.removeEventListener('scroll', positionPanel)
})
</script>

<template>
  <details ref="dropdown" class="multi-select" @toggle="positionPanel" @keydown.esc.stop="escape">
    <summary :aria-label="label">
      <span>{{ placeholder }}<span v-if="selected.length"> · {{ selected.length }}</span></span>
      <span aria-hidden="true">⌄</span>
    </summary>
    <div ref="panel" class="multi-panel" role="group" :aria-label="label">
      <label v-for="option in options" :key="option.value">
        <input v-model="selected" type="checkbox" :value="option.value" />
        <span>{{ option.label }}</span>
      </label>
    </div>
  </details>
</template>

<style scoped>
.multi-select { position: relative; min-width: 108px; }
summary { min-height: 32px; padding: 5px 8px; display: flex; justify-content: space-between; gap: 8px; align-items: center;
  cursor: pointer; font-size: 13px; border: 1px solid var(--control-border); border-radius: 6px; background: white; list-style: none; white-space: nowrap; }
summary::-webkit-details-marker { display: none; }
.multi-select[open] { z-index: 4; }
.multi-panel { position: absolute; top: calc(100% + 4px); left: 0; width: 220px; max-width: calc(100vw - 16px); max-height: 270px;
  overflow: auto; border: 1px solid var(--control-border); border-radius: 6px; background: white; padding: 4px; }
.multi-panel label { display: flex; align-items: center; gap: 8px; min-height: 30px; padding: 3px 6px; cursor: pointer; overflow-wrap: anywhere; }
.multi-panel label:hover { background: var(--row-hover); }
.multi-panel input { margin: 0; flex: none; }
.multi-panel label > span { min-width: 0; }
</style>
