<script setup>
import { onMounted, ref } from 'vue'
import AttachmentPicker from './AttachmentPicker.vue'
import { saveDownload, uploadAttachments } from '../lib/attachments.js'
import { formatDate, personName } from '../lib/domain.js'

const props = defineProps({ supplierId: Number, api: Object, editable: Boolean, users: Array })
const emit = defineEmits(['uploaded'])
const attachments = ref([])
const files = ref([])
const category = ref('资格证明')
const loading = ref(true)
const uploading = ref(false)
const downloading = ref(null)
const error = ref('')
const uploadErrors = ref([])

async function load() {
  loading.value = true
  try { attachments.value = (await props.api.get(`/suppliers/${props.supplierId}/attachments`)).items }
  catch (failure) { if (failure.name !== 'AbortError') error.value = failure.message }
  finally { loading.value = false }
}

async function upload() {
  if (!props.editable || !files.value.length || uploading.value) return
  error.value = ''
  uploading.value = true
  try {
    const submitted = files.value
    uploadErrors.value = await uploadAttachments(props.api, props.supplierId, submitted, category.value)
    files.value = uploadErrors.value.map(row => row.file)
    await load()
    if (uploadErrors.value.length < submitted.length) emit('uploaded', uploadErrors.value.length === 0)
  } catch (failure) {
    if (failure.name !== 'AbortError') error.value = failure.message
  } finally { uploading.value = false }
}

async function download(row) {
  if (downloading.value) return
  error.value = ''
  downloading.value = row.id
  try {
    const blob = await props.api.download(`/suppliers/${props.supplierId}/attachments/${row.id}/download`)
    saveDownload(blob, row.original_filename)
  } catch (failure) {
    if (failure.name !== 'AbortError') error.value = failure.message
  } finally { downloading.value = null }
}

onMounted(load)
</script>

<template>
  <div class="attachment-list">
    <form v-if="editable" class="inline-form" @submit.prevent="upload">
      <fieldset :disabled="uploading">
        <AttachmentPicker v-model:files="files" v-model:category="category" />
        <div class="inline-actions"><button class="btn btn-primary" :disabled="!files.length">{{ uploading ? '上传中' : '上传附件' }}</button></div>
      </fieldset>
    </form>
    <div v-if="error" class="notice notice-error" role="alert">{{ error }}</div>
    <ul v-if="uploadErrors.length" class="notice notice-error" role="alert">
      <li v-for="{ file, message } in uploadErrors" :key="file.name">{{ file.name }} · {{ message }}</li>
    </ul>
    <p v-if="loading" class="empty-state">正在加载附件</p>
    <p v-else-if="!attachments.length" class="empty-state">暂无附件</p>
    <ul v-else class="attached-files">
      <li v-for="row in attachments" :key="row.id">
        <div><strong>{{ row.original_filename }}</strong><small>{{ row.category }} · {{ Math.ceil(row.size_bytes / 1024) }} KB · {{ personName(users, row.uploaded_by) }} · {{ formatDate(row.created_at) }}</small></div>
        <button type="button" class="btn btn-outline" :disabled="downloading !== null" @click="download(row)">下载</button>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.inline-form { border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; margin-bottom: 12px; }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
.inline-actions { margin-top: 8px; text-align: right; }
.attached-files { padding: 0; list-style: none; }
.attached-files li { display: flex; align-items: center; justify-content: space-between; gap: 16px; border-bottom: 1px solid var(--border); padding: 10px 0; }
.attached-files strong { font-weight: 600; overflow-wrap: anywhere; }
.attached-files small { display: block; color: var(--text-secondary); }
.attachment-list ul.notice { display: block; padding-left: 28px; }
</style>
