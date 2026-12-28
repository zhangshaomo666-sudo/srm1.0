<script setup>
import MultiSelect from './MultiSelect.vue'
import { accountLabel, ITEM_STATUSES, QUALIFICATIONS, STAGES, TYPES } from '../lib/domain.js'

defineProps({ filters: Object, subCategories: Array, owners: Array, stages: { type: Array, default: () => STAGES } })
const options = values => values.map(value => ({ label: value, value }))
</script>

<template>
  <MultiSelect v-model="filters.supplier_type" label="供应类别" placeholder="全部类别" :options="options(TYPES)" />
  <MultiSelect v-model="filters.sub_category" label="二级分类" placeholder="全部二级分类" :options="options(subCategories)" />
  <MultiSelect v-model="filters.stage" label="合作阶段" placeholder="全部阶段" :options="options(stages)" />
  <MultiSelect v-model="filters.qualification_status" label="全部资质" placeholder="全部资质" :options="QUALIFICATIONS" />
  <MultiSelect v-model="filters.item_status" label="物料状态" placeholder="全部物料状态" :options="options(ITEM_STATUSES)" />
  <MultiSelect v-if="owners.length" v-model="filters.owner_id" label="负责人" placeholder="全部负责人"
    :options="owners.map(owner => ({ value: owner.id, label: accountLabel(owner) }))" />
</template>
