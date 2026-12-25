<script setup>
import Icon from './Icon.vue'
import logo from '../assets/tsingwin-logo.png'

defineEmits(['open'])
</script>

<template>
  <aside class="sidebar" aria-label="供应商管理导航">
    <div class="brand"><img :src="logo" alt="TsingWin" width="174" height="35" /></div>
    <nav class="main-nav" aria-label="业务模块">
      <button type="button" class="module-entry" aria-current="page" aria-label="供应商管理" title="供应商管理" @click="$emit('open')">
        <Icon name="box" :size="18" /><span>供应商管理</span>
      </button>
    </nav>
  </aside>
</template>

<style scoped>
.sidebar { width: var(--sidebar-width); height: 100dvh; position: fixed; inset: 0 auto 0 0; z-index: 20; background: var(--surface); border-right: 1px solid var(--border); }
.brand { height: 52px; display: flex; align-items: center; padding: 0 18px; border-bottom: 1px solid var(--border); }
.brand img { display: block; width: 174px; height: auto; max-width: 100%; }
.main-nav { padding: 18px 12px; }
.module-entry { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 40px; padding: 0 12px; border: 0; border-radius: 8px; background: var(--primary); color: var(--surface); font-weight: 600; }
.module-entry:hover { background: var(--primary-hover); }
.module-entry:focus-visible { outline-offset: 3px; }
@media (max-width: 760px) {
  .sidebar { position: static; width: auto; height: 52px; display: flex; align-items: center; border-right: 0; border-bottom: 1px solid var(--border); }
  .brand { height: auto; padding-inline: 12px; border: 0; }
  .brand img { width: 118px; }
  .main-nav { padding: 0 8px; }
  .module-entry { min-height: 32px; padding-inline: 9px; font-size: 12px; }
}
</style>
