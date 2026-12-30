<script setup>
import Icon from './Icon.vue'
import tsingwinLogo from '../assets/tsingwin-logo.png'
import { branding } from '../lib/product.js'

defineEmits(['open'])
</script>

<template>
  <aside class="sidebar" :aria-label="`${branding?.entity_label || '供应商'}管理导航`">
    <div v-if="branding" class="brand">
      <img v-if="branding.logo_path === '/tsingwin-logo.png'" :src="tsingwinLogo" :alt="branding.company_name" />
      <template v-else><img class="brand-mark" :src="branding.logo_path" alt="" /><strong>{{ branding.company_name }}</strong></template>
    </div>
    <nav class="main-nav" aria-label="业务模块">
      <button type="button" class="module-entry" aria-current="page" :aria-label="`${branding?.entity_label || '供应商'}管理`" @click="$emit('open')">
        <Icon name="box" :size="18" /><span>{{ branding?.entity_label || '供应商' }}管理</span>
      </button>
    </nav>
  </aside>
</template>

<style scoped>
.sidebar { width: var(--sidebar-width); height: 100dvh; position: fixed; inset: 0 auto 0 0; z-index: 20; background: var(--surface); border-right: 1px solid var(--border); }
.brand { height: 52px; display: flex; align-items: center; padding: 0 18px; border-bottom: 1px solid var(--border); }
.brand img { display: block; width: auto; height: auto; max-width: 174px; max-height: 34px; object-fit: contain; }
.brand .brand-mark { width: auto; height: 24px; max-width: 28px; object-fit: contain; flex-shrink: 0; margin-right: 8px; }
.brand strong { min-width: 0; overflow-wrap: anywhere; }
.main-nav { padding: 18px 12px; }
.module-entry { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 40px; padding: 0 12px; border: 0; border-radius: 8px; background: var(--primary); color: var(--surface); font-weight: 600; }
.module-entry:hover { background: var(--primary-hover); }
.module-entry:focus-visible { outline-offset: 3px; }
@media (max-width: 760px) {
  .sidebar { position: static; width: auto; height: 52px; display: flex; align-items: center; border-right: 0; border-bottom: 1px solid var(--border); }
  .brand { height: auto; padding-inline: 12px; border: 0; }
  .brand img { max-width: 118px; max-height: 28px; }
  .brand .brand-mark { height: 22px; max-width: 26px; margin-right: 8px; }
  .brand strong { min-width: 0; overflow-wrap: anywhere; }
  .main-nav { padding: 0 8px; }
  .module-entry { min-height: 32px; padding-inline: 9px; font-size: 12px; }
}
</style>
