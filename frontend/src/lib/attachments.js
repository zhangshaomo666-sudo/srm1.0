export const PARTIAL_UPLOAD_MESSAGE = '供应商档案已创建，但附件上传失败，请进入详情补传'

export async function uploadAttachments(api, supplierId, files, category) {
  const failures = []
  for (const file of files) {
    const form = new FormData()
    form.set('file', file)
    form.set('category', category)
    try {
      await api.post(`/suppliers/${supplierId}/attachments`, form)
    } catch (error) {
      if (error.name === 'AbortError') throw error
      failures.push({ file, message: error.message })
    }
  }
  return failures
}

export function saveDownload(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
