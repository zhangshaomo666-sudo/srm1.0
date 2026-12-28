import assert from 'node:assert/strict'
import { fetchAllPages, filterSuppliers } from '../src/lib/collections.js'
import { combineCsv } from '../src/lib/csv.js'

const checks = []
async function check(name, run) {
  await run()
  checks.push(name)
  console.log(`PASS ${name}`)
}

function page(items, total, number = 1) {
  return { items, total, page: number, page_size: 100 }
}
function apiPages(responses) {
  const calls = []
  return {
    calls,
    async get(path, params) {
      calls.push({ path, params })
      const response = responses[params.page - 1]
      if (response instanceof Error) throw response
      return response
    },
  }
}
const rows = Array.from({ length: 120 }, (_, index) => ({ id: index + 1, supplier_name: `供应商 ${index + 1}` }))

await check('all authorized pages are fetched with existing query parameters', async () => {
  const api = apiPages([page(rows.slice(0, 100), 120), page(rows.slice(100), 120, 2)])
  const result = await fetchAllPages(api, '/suppliers/inventory', { keyword: 'SKU-A100' })
  assert.deepEqual(result, { items: rows, total: 120 })
  assert.deepEqual(api.calls, [
    { path: '/suppliers/inventory', params: { keyword: 'SKU-A100', page: 1, page_size: 100 } },
    { path: '/suppliers/inventory', params: { keyword: 'SKU-A100', page: 2, page_size: 100 } },
  ])
})

await check('empty authorized scope remains an empty result', async () => {
  const api = apiPages([page([], 0)])
  assert.deepEqual(await fetchAllPages(api, '/suppliers'), { items: [], total: 0 })
  assert.equal(api.calls.length, 1)
})

await check('changing totals and duplicate IDs reject incomplete snapshots', async () => {
  await assert.rejects(fetchAllPages(apiPages([
    page(rows.slice(0, 100), 120), page(rows.slice(100), 121, 2),
  ]), '/suppliers'), /数据已变化/)
  await assert.rejects(fetchAllPages(apiPages([
    page(rows.slice(0, 100), 120), page([rows[0], ...rows.slice(101)], 120, 2),
  ]), '/suppliers'), /数据已变化/)
})

await check('invalid metadata, partial pages and invalid IDs fail closed', async () => {
  for (const data of [
    null,
    { ...page([], 0), page: 2 },
    { ...page([], 0), page_size: 20 },
    { ...page([], 0), total: -1 },
    { ...page([], 0), total: 0.5 },
    page(rows.slice(0, 99), 120),
    page([{ id: 0 }], 1),
    page([{ id: '1' }], 1),
  ]) await assert.rejects(fetchAllPages(apiPages([data]), '/suppliers'), /数据/)
  await assert.rejects(fetchAllPages(apiPages([page(rows.slice(0, 100), 1000001)]), '/suppliers'), /数据量过大/)
})

await check('request errors propagate without returning partial inventory', async () => {
  await assert.rejects(fetchAllPages(apiPages([
    page(rows.slice(0, 100), 120), new Error('request cancelled'),
  ]), '/suppliers/inventory'), /request cancelled/)
})

const suppliers = [
  { id: 1, supplier_name: '华东精密', supplier_code: 'SUP-2026-0001', supplier_type: '原材料', stage: '打样评测', grade: 'A级核心', owner_id: 7, need_support: true, followup_overdue: true, qualification_status: 'expiring', contact_info: 'Buyer@Example.com' },
  { id: 2, supplier_name: '华北制造', supplier_code: 'SUP-2026-0002', supplier_type: '代工生产', stage: '商务议价', grade: 'B级常规', owner_id: 8, need_support: false, followup_overdue: false, qualification_status: 'expired' },
  { id: 3, supplier_name: '华南物料', supplier_code: 'SUP-2026-0003', supplier_type: '原材料', stage: '合格准入', grade: 'A级核心', owner_id: 7, need_support: false, followup_overdue: false, qualification_status: 'valid' },
  { id: 4, supplier_name: '西部物流', supplier_code: 'SUP-2026-0004', supplier_type: '物流仓储', stage: '冻结停用', grade: 'C级备选', owner_id: 8, need_support: true, followup_overdue: false, qualification_status: 'missing' },
  { id: 5, supplier_name: '东方耗材', supplier_code: 'SUP-2026-0005', supplier_type: '耗材辅料', stage: '观察整改', grade: '待评估', owner_id: 7, need_support: false, followup_overdue: true, qualification_status: 'valid' },
]
const ids = result => result.map(row => row.id)

await check('left category and qualification scopes compose with detailed conditions', () => {
  assert.deepEqual(ids(filterSuppliers(suppliers, { stage: '合格准入' })), [3])
  assert.deepEqual(ids(filterSuppliers(suppliers, { qualification_status: ['expiring', 'expired'] })), [1, 2])
  assert.deepEqual(ids(filterSuppliers(suppliers, {
    supplier_type: '原材料', stage: '合格准入', grade: 'A级核心', owner_id: '7',
  })), [3])
  assert.deepEqual(ids(filterSuppliers(suppliers, {
    qualification_status: ['expiring', 'expired'], stage: '商务议价', grade: 'B级常规', owner_id: '8',
  })), [2])
  assert.deepEqual(ids(filterSuppliers(suppliers, {
    qualification_status: ['expiring', 'expired'], stage: '合格准入',
  })), [])
})

await check('category, owner, support, overdue and grade filters compose', () => {
  assert.deepEqual(ids(filterSuppliers(suppliers, {
    supplier_type: '原材料', owner_id: '7', need_support: true, overdue: true, grade: 'A级核心',
  })), [1])
  assert.deepEqual(ids(filterSuppliers(suppliers, { qualification_status: 'missing' })), [4])
  assert.deepEqual(ids(filterSuppliers(suppliers, {
    overdue: true, stage: '观察整改', grade: '待评估', owner_id: '7',
  })), [5])
  assert.deepEqual(ids(filterSuppliers(suppliers, { overdue: true, owner_id: '8' })), [])
  assert.deepEqual(ids(filterSuppliers(suppliers, { supplier_type: '服务外包' })), [])
})

await check('keyword searches do not infer hidden contact fields', () => {
  const masked = suppliers.map(({ contact_info, ...row }) => row)
  assert.deepEqual(ids(filterSuppliers(suppliers, { keyword: ' buyer@example.COM ' })), [1])
  assert.deepEqual(ids(filterSuppliers(masked, { keyword: 'buyer@example.com' })), [])
  assert.deepEqual(ids(filterSuppliers(masked, { keyword: 'sup-2026-0002' })), [2])
  assert.deepEqual(ids(filterSuppliers(masked, { keyword: '华南' })), [3])
  assert.equal(masked.some(row => Object.hasOwn(row, 'contact_info')), false)
})

const csv = value => new Blob(['\uFEFF', value], { type: 'text/csv;charset=utf-8' })
await check('multi-filter CSV preserves BOM, quoted fields and formula protection', async () => {
  const first = csv('id,supplier_code,supplier_name,remark\r\n1,SUP-2026-0001,"华东,精密","第一行\r\n第二行"\r\n2,SUP-2026-0002,"含""引号""",\'=HYPERLINK(A1)\r\n')
  const second = csv('id,supplier_code,supplier_name,remark\r\n2,SUP-2026-0002,"含""引号""",\'=HYPERLINK(A1)\r\n3,SUP-2026-0003,华南,\'\t=SUM(A1:A2)\r\n')
  const merged = await combineCsv([first, second])
  const bytes = new Uint8Array(await merged.arrayBuffer())
  assert.deepEqual(Array.from(bytes.slice(0, 3)), [0xef, 0xbb, 0xbf])
  assert.equal(new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes), '\uFEFFid,supplier_code,supplier_name,remark\r\n1,SUP-2026-0001,"华东,精密","第一行\r\n第二行"\r\n2,SUP-2026-0002,"含""引号""",\'=HYPERLINK(A1)\r\n3,SUP-2026-0003,华南,\'\t=SUM(A1:A2)\r\n')
  assert.equal(merged.type, 'text/csv;charset=utf-8')
})

await check('single CSV stays unchanged and empty filtered exports remain valid', async () => {
  const source = csv('supplier_code,supplier_name\r\n')
  assert.equal(await combineCsv([source]), source)
  assert.equal(await (await combineCsv([source, source])).text(), 'supplier_code,supplier_name\r\n')
})

await check('mismatched or malformed CSV cannot silently merge', async () => {
  const valid = csv('supplier_code,supplier_name\r\nSUP-2026-0001,华东\r\n')
  await assert.rejects(combineCsv([valid, csv('supplier_code,remark\r\nSUP-2026-0002,说明\r\n')]), /导出字段不一致/)
  await assert.rejects(combineCsv([valid, csv('supplier_code,supplier_name\r\nSUP-2026-0002,华南,额外字段\r\n')]), /导出文件格式异常/)
  await assert.rejects(combineCsv([valid, csv('supplier_code,supplier_name\r\nSUP-2026-0002,"未闭合\r\n')]), /导出文件格式异常/)
  await assert.rejects(combineCsv([csv('id,supplier_name\r\n'), csv('id,supplier_name\r\n')]), /缺少供应商编码/)
  await assert.rejects(combineCsv([]), /导出文件为空/)
})

console.log(`\n${checks.length} data helper checks passed.`)
