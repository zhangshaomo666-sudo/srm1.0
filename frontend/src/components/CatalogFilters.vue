<script setup>
import { computed, watch } from 'vue'
import MultiSelect from './MultiSelect.vue'
import { accountLabel } from '../lib/domain.js'
import { features, rules, options, dictName, stageName } from '../lib/product.js'

const OTHER_PARENT = '__other__'
const props = defineProps({
  filters: { type: Object, required: true },
  subCategoryOptions: { type: Array, default: () => [] },
  owners: { type: Array, default: () => [] },
  stages: { type: Array, default: () => [] },
})

const categoryOptions = computed(() => options('category', true))
const categoryOrder = computed(() => new Map(categoryOptions.value.map((item, index) => [item.value, index])))

const subCategoryGroups = computed(() => {
  const selectedTypes = props.filters.supplier_type || []
  if (!selectedTypes.length) return []

  const orderedTypes = [...new Set(selectedTypes)].sort(
    (left, right) => (categoryOrder.value.get(left) ?? Number.MAX_SAFE_INTEGER)
      - (categoryOrder.value.get(right) ?? Number.MAX_SAFE_INTEGER),
  )

  const groups = []
  for (const parentCode of orderedTypes) {
    const matched = props.subCategoryOptions.filter(item => item.parent_code === parentCode)
    if (!matched.length) continue
    const seen = new Set()
    const groupOptions = []
    for (const item of matched) {
      if (seen.has(item.code)) continue
      seen.add(item.code)
      groupOptions.push({ value: item.code, label: item.name || dictName('sub_category', item.code) })
    }
    if (groupOptions.length) {
      groups.push({ key: parentCode, label: dictName('category', parentCode), options: groupOptions })
    }
  }

  // Only include orphaned "__other__" custom entries if any exist and at least one selected category has sub-items
  const otherItems = props.subCategoryOptions.filter(item => item.parent_code === OTHER_PARENT)
  if (otherItems.length && groups.length) {
    const seen = new Set()
    const otherOptions = []
    for (const item of otherItems) {
      if (seen.has(item.code)) continue
      seen.add(item.code)
      otherOptions.push({ value: item.code, label: item.name || item.code })
    }
    if (otherOptions.length) {
      groups.push({ key: OTHER_PARENT, label: '其他 / 自定义', options: otherOptions })
    }
  }
  return groups
})

const validSubCategoryCodes = computed(() => new Set(
  subCategoryGroups.value.flatMap(group => group.options.map(option => option.value)),
))

// Auto-prune selected sub_category values whenever primary categories or live options change
watch([validSubCategoryCodes, () => props.filters.sub_category], () => {
  const current = props.filters.sub_category || []
  if (!current.length) return
  const next = current.filter(code => validSubCategoryCodes.value.has(code))
  if (next.length !== current.length) {
    props.filters.sub_category = next
  }
}, { immediate: true })
</script>

<template>
  <MultiSelect v-model="filters.supplier_type" label="供应类别" placeholder="全部类别"
    :multiple="rules.allow_multi_select_filters" :options="categoryOptions" />
  <MultiSelect v-if="subCategoryGroups.length" v-model="filters.sub_category" label="二级分类" placeholder="全部二级分类"
    :multiple="rules.allow_multi_select_filters" :groups="subCategoryGroups" />
  <MultiSelect v-model="filters.stage" label="合作阶段" placeholder="全部阶段"
    :multiple="rules.allow_multi_select_filters" :options="stages.map(value => ({ value, label: stageName(value) }))" />
  <MultiSelect v-if="features.enable_qualification_tracking" v-model="filters.qualification_status" label="全部资质" placeholder="全部资质"
    :multiple="rules.allow_multi_select_filters" :options="options('qualification_status')" />
  <MultiSelect v-model="filters.item_status" label="物料状态" placeholder="全部物料状态"
    :multiple="rules.allow_multi_select_filters" :options="options('item_status', true)" />
  <MultiSelect v-if="owners.length" v-model="filters.owner_id" label="负责人" placeholder="全部负责人"
    :multiple="rules.allow_multi_select_filters" :options="owners.map(owner => ({ value: owner.id, label: accountLabel(owner) }))" />
</template>
