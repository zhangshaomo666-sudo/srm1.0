import { statusSemantic } from './product.js'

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

export const emptyCatalogFilters = () => ({
  supplier_type: [], sub_category: [], stage: [], owner_id: [], qualification_status: [], item_status: [],
})

function values(value) {
  return Array.isArray(value) ? value : value === undefined || value === null || value === '' ? [] : [value]
}

export function matchesCatalog(row, filters, stocks) {
  for (const field of ['supplier_type', 'sub_category', 'stage', 'owner_id', 'qualification_status']) {
    const selected = values(filters[field])
    if (selected.length && !selected.some(value => String(value) === String(row[field]))) return false
  }
  const statuses = values(filters.item_status)
  return (!filters.low_stock && !statuses.length) || stocks.some(status =>
    (!filters.low_stock || statusSemantic(status) === 'tight') && (!statuses.length || statuses.includes(status)))
}

/** Filter only rows and fields already returned by the authorized API. */
export function filterSuppliers(items, filters = {}) {
  const keyword = String(filters.keyword || '').trim().toLocaleLowerCase('zh-CN')
  return items.filter(row => {
    if (keyword && ![row.supplier_name, row.supplier_code, row.contact_info]
      .some(value => typeof value === 'string' && value.toLocaleLowerCase('zh-CN').includes(keyword))) return false
    if (!matchesCatalog(row, filters, (row.items || []).map(item => item.status))) return false
    const grades = values(filters.grade)
    if (grades.length && !grades.includes(row.grade)) return false
    if (filters.need_support && !row.need_support) return false
    if (filters.overdue && !row.followup_overdue) return false
    return true
  })
}
