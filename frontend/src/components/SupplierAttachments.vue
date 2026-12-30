<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import AttachmentPicker from './AttachmentPicker.vue'
import OverlayPanel from './OverlayPanel.vue'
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
const previewingId = ref(null)
const preview = ref(null)
const error = ref('')
const uploadErrors = ref([])

function previewKind(row) {
  const mime = (row?.content_type || '').toLowerCase()
  const name = (row?.original_filename || '').toLowerCase()
  if (mime === 'application/pdf' || name.endsWith('.pdf')) return 'pdf'
  if (mime.startsWith('image/') || /\.(png|jpe?g|webp|gif)$/.test(name)) return 'image'
  return null
}

function closePreview() {
  if (preview.value?.url) URL.revokeObjectURL(preview.value.url)
  preview.value = null
}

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

async function openPreview(row) {
  const kind = previewKind(row)
  if (!kind || previewingId.value !== null) return
  error.value = ''
  previewingId.value = row.id
  try {
    const blob = await props.api.download(`/suppliers/${props.supplierId}/attachments/${row.id}/download`)
    const typedBlob = row.content_type && blob.type !== row.content_type
      ? new Blob([blob], { type: row.content_type })
      : blob
    closePreview()
    preview.value = { row, kind, url: URL.createObjectURL(typedBlob) }
  } catch (failure) {
    if (failure.name !== 'AbortError') error.value = failure.message || '预览加载失败'
  } finally { previewingId.value = null }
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
onBeforeUnmount(closePreview)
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
        <div class="attached-meta">
          <strong>{{ row.original_filename }}</strong>
          <small>{{ row.category }} · {{ Math.ceil(row.size_bytes / 1024) }} KB · {{ personName(users, row.uploaded_by) }} · {{ formatDate(row.created_at) }}</small>
        </div>
        <div class="attached-actions">
          <button v-if="previewKind(row)" type="button" class="btn btn-outline" :disabled="previewingId !== null || downloading !== null" @click="openPreview(row)">
            {{ previewingId === row.id ? '加载中…' : '预览' }}
          </button>
          <button type="button" class="btn btn-outline" :disabled="downloading !== null" @click="download(row)">
            {{ downloading === row.id ? '下载中…' : '下载' }}
          </button>
        </div>
      </li>
    </ul>

    <OverlayPanel v-if="preview" :title="preview.row.original_filename" kind="modal" @close="closePreview">
      <template #subtitle>
        <p class="preview-subtitle">{{ preview.row.category }} · {{ Math.ceil(preview.row.size_bytes / 1024) }} KB</p>
      </template>
      <div class="modal-body preview-body">
        <img v-if="preview.kind === 'image'" :src="preview.url" :alt="preview.row.original_filename" class="image-preview" />
        <iframe v-else :src="preview.url" :title="preview.row.original_filename" class="pdf-preview"></iframe>
      </div>
      <footer class="modal-footer">
        <button type="button" class="btn btn-outline" :disabled="downloading !== null" @click="download(preview.row)">下载原文件</button>
        <button type="button" class="btn btn-primary" @click="closePreview">关闭</button>
      </footer>
    </OverlayPanel>
  </div>
</template>

<style scoped>
.inline-form { border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; margin-bottom: 12px; }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
.inline-actions { margin-top: 8px; text-align: right; }
.attached-files { padding: 0; margin: 0; list-style: none; }
.attached-files li { display: flex; align-items: center; justify-content: space-between; gap: 16px; border-bottom: 1px solid var(--border); padding: 10px 0; }
.attached-meta { min-width: 0; }
.attached-files strong { display: block; font-weight: 500; color: var(--text-primary); overflow-wrap: anywhere; }
.attached-files small { display: block; color: var(--text-secondary); margin-top: 2px; font-size: 12px; }
.attached-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.attachment-list ul.notice { display: block; padding-left: 28px; }
.preview-subtitle { margin: 2px 0 0; font-size: 12px; color: var(--text-secondary); }
.preview-body { display: flex; justify-content: center; align-items: center; background: var(--surface-secondary); min-height: 360px; padding: 16px; }
.image-preview { max-width: 100%; max-height: 68vh; object-fit: contain; border-radius: 6px; background: var(--surface); box-shadow: 0 2px 10px rgb(17 24 39 / 8%); }
.pdf-preview { width: 100%; height: min(68vh, 640px); border: 1px solid var(--border); border-radius: 6px; background: var(--surface); }
@media (max-width: 540px) {
  .attached-files li { flex-direction: column; align-items: flex-start; gap: 10px; }
}
</style>
