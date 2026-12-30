<script setup>
import { getCurrentInstance, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from './Icon.vue'
import { isTopOverlay, registerOverlay, unregisterOverlay } from './overlayState.js'

const props = defineProps({ title: String, kind: { type: String, default: 'modal' }, wide: Boolean, closeDisabled: Boolean })
const emit = defineEmits(['close'])
const panel = ref(null)
const titleId = `panel-title-${getCurrentInstance().uid}`
const overlayToken = Symbol('overlay')
let mounted = false

function close() { if (!props.closeDisabled && isTopOverlay(overlayToken)) emit('close') }
function keydown(event) {
  if (!isTopOverlay(overlayToken)) return
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
  if (event.key !== 'Tab') return
  const items = [...panel.value.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]')]
    .filter(element => element.getClientRects().length)
  if (!items.length) { event.preventDefault(); panel.value.focus(); return }
  const first = items[0], last = items.at(-1)
  if (event.shiftKey && (document.activeElement === first || document.activeElement === panel.value)) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
}
onMounted(async () => {
  mounted = true
  registerOverlay(overlayToken, panel.value)
  await nextTick()
  if (mounted && isTopOverlay(overlayToken)) panel.value?.focus()
})
onBeforeUnmount(() => {
  mounted = false
  unregisterOverlay(overlayToken)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="overlay-slide" appear>
      <div class="modal-backdrop" :class="{ 'drawer-backdrop': kind === 'drawer' }" @mousedown.self="close">
        <section ref="panel" class="overlay-panel" :class="kind === 'drawer' ? 'supplier-drawer' : ['modal', { 'modal-wide': wide }]" role="dialog" aria-modal="true" :aria-labelledby="titleId" tabindex="-1" @keydown="keydown">
          <header class="modal-header">
            <div class="overlay-heading"><h2 :id="titleId">{{ title }}</h2><slot name="subtitle" /></div>
            <button type="button" class="icon-button close-overlay" aria-label="关闭窗口" title="关闭" :disabled="closeDisabled" @click="close">
              <Icon name="close" :size="18" />
            </button>
          </header>
          <slot />
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.overlay-panel {
  outline: none;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  background: var(--surface, #fff);
  border: 1px solid var(--border, #EAE6F2);
  border-radius: var(--radius, 8px);
  box-shadow: 0 8px 24px rgb(17 24 39 / 12%);
}
.modal-wide {
  width: min(860px, calc(100vw - 32px));
  max-width: 100%;
  overflow: hidden;
}
.overlay-heading { min-width: 0; overflow-wrap: anywhere; }
.close-overlay {
  flex-shrink: 0;
  width: 32px;
  height: 32px;
  color: var(--text-secondary, #6B7280);
  border-radius: var(--control-radius, 6px);
}
.close-overlay:hover:not(:disabled) {
  background: var(--row-hover, #FAF5FF);
  color: var(--text-primary, #111827);
}
.overlay-heading h2 { margin: 0; font-size: 16px; line-height: 1.4; font-weight: 600; color: var(--text-primary, #111827); }
.supplier-drawer {
  width: min(820px, 94vw);
  height: 100dvh;
  margin-left: auto;
  border-radius: 0;
  border-left: 1px solid var(--control-border, #E2DCEB);
  border-top: 0;
  border-right: 0;
  border-bottom: 0;
  box-shadow: -4px 0 20px rgb(17 24 39 / 10%);
}
.drawer-backdrop { justify-content: flex-end; padding: 0; }
.overlay-slide-enter-active, .overlay-slide-leave-active { transition: opacity .16s ease; }
.overlay-slide-enter-active .supplier-drawer, .overlay-slide-leave-active .supplier-drawer { transition: transform .22s cubic-bezier(.22, 1, .36, 1); }
.overlay-slide-enter-active .modal, .overlay-slide-leave-active .modal { transition: transform .16s ease, opacity .16s ease; }
.overlay-slide-enter-from, .overlay-slide-leave-to { opacity: 0; }
.overlay-slide-enter-from .supplier-drawer, .overlay-slide-leave-to .supplier-drawer { transform: translateX(100%); }
.overlay-slide-enter-from .modal, .overlay-slide-leave-to .modal { transform: translateY(8px) scale(.98); opacity: 0; }
@media (max-width: 640px) { .supplier-drawer { width: 100vw; } }
@media (prefers-reduced-motion: reduce) {
  .overlay-slide-enter-active, .overlay-slide-leave-active,
  .overlay-slide-enter-active .supplier-drawer, .overlay-slide-leave-active .supplier-drawer,
  .overlay-slide-enter-active .modal, .overlay-slide-leave-active .modal { transition: none !important; }
}
</style>
