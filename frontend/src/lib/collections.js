const PAGE_SIZE = 100
const MAX_PAGES = 10000

function validatePage(data, page, total = null) {
  if (!data || !Array.isArray(data.items) || !Number.isSafeInteger(data.total) || data.total < 0
    || data.page !== page || data.page_size !== PAGE_SIZE) {
    throw new Error('数据格式异常，请刷新重试')
  }
  if (total !== null && data.total !== total) throw new Error('数据已变化，请刷新')
  const expected = Math.max(0, Math.min(PAGE_SIZE, data.total - (page - 1) * PAGE_SIZE))
  if (data.items.length !== expected || !data.items.every(row => row && Number.isSafeInteger(row.id) && row.id > 0)) {
    throw new Error('数据不完整，请刷新重试')
  }
  return data
}

/** Read all pages through the current identity's HTTP API, never widening scope. */
export async function fetchAllPages(api, path, params = {}) {
  const first = validatePage(await api.get(path, { ...params, page: 1, page_size: PAGE_SIZE }), 1)
  const pages = Math.max(1, Math.ceil(first.total / PAGE_SIZE))
  if (pages > MAX_PAGES) throw new Error('数据量过大，请缩小查询范围')
  const items = []
  const identities = new Set()
  function append(rows) {
    for (const row of rows) {
      if (identities.has(row.id)) throw new Error('数据已变化，请刷新')
      identities.add(row.id)
      items.push(row)
    }
  }
  append(first.items)
  for (let page = 2; page <= pages; page++) {
    const data = validatePage(await api.get(path, { ...params, page, page_size: PAGE_SIZE }), page, first.total)
    append(data.items)
  }
  if (items.length !== first.total) throw new Error('数据不完整，请刷新重试')
  return { items, total: first.total }
}

/** Filter only rows and fields already returned by the authorized API. */
export function filterSuppliers(items, filters = {}) {
  const keyword = String(filters.keyword || '').trim().toLocaleLowerCase('zh-CN')
  return items.filter(row => {
    if (keyword && ![row.supplier_name, row.supplier_code, row.contact_info]
      .some(value => typeof value === 'string' && value.toLocaleLowerCase('zh-CN').includes(keyword))) return false
    if (filters.supplier_type && row.supplier_type !== filters.supplier_type) return false
    if (filters.sub_category && row.sub_category !== filters.sub_category) return false
    if (filters.low_stock && !row.items?.some(item => item.status === '紧张预警')) return false
    if (filters.stage && row.stage !== filters.stage) return false
    if (filters.grade && row.grade !== filters.grade) return false
    if (filters.owner_id !== '' && filters.owner_id != null && String(row.owner_id) !== String(filters.owner_id)) return false
    if (filters.need_support && !row.need_support) return false
    if (filters.overdue && !row.followup_overdue) return false
    if (filters.qualification_status === 'alert') {
      if (!['expired', 'expiring'].includes(row.qualification_status)) return false
    } else if (filters.qualification_status && row.qualification_status !== filters.qualification_status) return false
    return true
  })
}
