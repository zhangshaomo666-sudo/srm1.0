<script setup>
defineProps({ fields: { type: Array, required: true } })
const values = defineModel({ type: Object, required: true })

function setValue(field, raw) {
  const numeric = ['integer', 'number'].includes(field.type)
  const value = raw === '' ? null : numeric ? Number(raw) : field.type === 'boolean' ? raw === 'true' : raw
  values.value = { ...values.value, [field.code]: value }
}
</script>

<template>
  <label v-for="field in fields" :key="field.code" class="field">
    {{ field.name }}
    <select v-if="field.type === 'select' || field.type === 'boolean'" :value="values[field.code] ?? ''"
      @change="setValue(field, $event.target.value)">
      <option value="">未填写</option>
      <template v-if="field.type === 'boolean'"><option value="true">是</option><option value="false">否</option></template>
      <option v-else v-for="option in field.options" :key="option" :value="option">{{ option }}</option>
    </select>
    <input v-else :type="field.type === 'date' ? 'date' : field.type === 'text' ? 'text' : 'number'"
      :step="field.type === 'integer' ? 1 : 'any'" :maxlength="field.type === 'text' ? field.max_length : undefined"
      :value="values[field.code] ?? ''" @input="setValue(field, $event.target.value)" />
  </label>
</template>
