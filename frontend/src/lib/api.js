export function createApi(employeeCode, signal) {
  const headers = { 'X-User-Id': employeeCode, 'X-Client-Source': 'web' }
  async function request(method, path, params, payload, blob = false) {
    const query = new URLSearchParams()
    Object.entries(params || {}).forEach(([key, value]) => {
      if (Array.isArray(value)) value.forEach(entry => query.append(key, String(entry)))
      else if (value !== '' && value !== null && value !== undefined) query.set(key, String(value))
    })
    const form = payload instanceof FormData
    const response = await fetch(`/api${path}${query.size ? `?${query}` : ''}`, {
      method, signal,
      headers: payload === undefined || form ? headers : { ...headers, 'Content-Type': 'application/json' },
      body: form || payload === undefined ? payload : JSON.stringify(payload),
      cache: 'no-store',
    })
    if (!response.ok) {
      let detail
      try { detail = (await response.json()).detail } catch { /* proxy might return HTML */ }
      const fieldNames = {
        supplier_name: '企业名称', contact_name: '联系人', contact_info: '联系方式',
        support_detail: '支持说明', sku_code: '物料编码', available_stock: '参考库存',
        moq: '起订数量', lead_time_days: '交期', unit_cost: '参考底价', owner_id: '负责人',
        sub_category: '二级分类', completion_time_metric: '完成时间指标',
      }
      const statusMessages = { 401: '账号不可用，请重新选择', 403: '无操作权限', 404: '记录不存在或无法访问' }
      const message = statusMessages[response.status] || (Array.isArray(detail)
        ? detail.map(item => `${fieldNames[item.loc?.at(-1)] || '输入内容'}：${item.msg}`).join('；')
        : typeof detail === 'string' ? detail : `请求失败（${response.status}），请稍后重试`)
      const error = new Error(message)
      error.status = response.status
      throw error
    }
    return blob ? response.blob() : response.json()
  }
  return Object.freeze({
    get: (path, params) => request('GET', path, params),
    post: (path, payload) => request('POST', path, null, payload),
    patch: (path, payload) => request('PATCH', path, null, payload),
    download: (path, params) => request('GET', path, params, undefined, true),
    export: params => request('GET', '/suppliers/export', params, undefined, true),
  })
}

export const isAbort = error => error?.name === 'AbortError'
