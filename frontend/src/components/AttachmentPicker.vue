<script setup>
import { rules } from '../lib/product.js'
defineProps({ files: { type: Array, required: true }, category: { type: String, required: true } })
const emit = defineEmits(['update:files', 'update:category'])

function selectFiles(event) {
  emit('update:files', Array.from(event.target.files))
  event.target.value = ''
}
</script>

<template>
  <div class="attachment-picker">
    <label class="field">附件分类<select :value="category" @change="emit('update:category', $event.target.value)">
      <option>资格证明</option><option>营业执照</option><option>其他</option>
    </select></label>
    <label class="field">选择附件<input type="file" multiple
      :accept="rules.attachment_allowed_exts?.join(',')" @change="selectFiles" /></label>
    <small class="muted-text">每个文件最多 10 MB，支持 PDF、图片、Word 和 Excel。</small>
    <ul v-if="files.length" class="attachment-queue" aria-label="待上传附件">
      <li v-for="(file, index) in files" :key="index">
        <span>{{ file.name }}</span>
        <button type="button" class="btn btn-link" @click="emit('update:files', files.filter((_, i) => i !== index))"
          :aria-label="'移除待上传文件 ' + file.name">移除</button>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.attachment-picker { display: grid; grid-template-columns: minmax(0, 145px) minmax(0, 1fr); align-items: start; gap: 8px 12px; }
.attachment-picker > small, .attachment-queue { grid-column: 1 / -1; }
.attachment-picker input { min-width: 0; }
.attachment-queue { list-style: none; display: grid; margin: 0; padding: 0; }
.attachment-queue li { display: flex; align-items: center; justify-content: space-between; gap: 10px; overflow-wrap: anywhere; }
@media (max-width: 600px) { .attachment-picker { grid-template-columns: minmax(0, 1fr); } }
</style>
