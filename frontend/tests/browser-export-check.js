// Verify scoped CSV exports using the server's authorized rows and safe cells.
async (page) => {
  page.setDefaultTimeout(10000)
  const assert = (value, message) => { if (!value) throw new Error(message) }
  const account = page.getByLabel('账号菜单')
  if (await account.inputValue() !== 'EMP003') {
    const ready = page.waitForResponse(response => response.url().includes('/api/users') && response.request().headers()['x-user-id'] === 'EMP003')
    await account.selectOption('EMP003'); await ready
  }
  if (await page.getByRole('dialog').count()) await page.getByRole('button', { name: '关闭窗口', exact: true }).last().click()
  await page.getByRole('button', { name: '供应商名录', exact: true }).click()
  async function readSuppliers(filters = {}) {
    const rows = []
    for (let number = 1; ; number++) {
      const url = new URL('/api/suppliers', page.url())
      url.search = new URLSearchParams({ ...filters, page: String(number), page_size: '100' }).toString()
      const response = await page.request.get(url.href, { headers: { 'X-User-Id': 'EMP003', 'X-Client-Source': 'web' } })
      assert(response.ok(), `Source request failed for page ${number}`)
      const data = await response.json()
      rows.push(...data.items)
      if (rows.length === data.total) return rows
      assert(data.items.length > 0 && rows.length < data.total, 'Incomplete source pagination')
    }
  }
  const sourceRows = await readSuppliers()
  const sample = predicate => {
    const row = sourceRows.find(predicate)
    assert(row, 'Export scope fixture missing')
    return row
  }
  const stageSample = sample(() => true)
  const qualificationSample = sample(row => ['expired', 'expiring'].includes(row.qualification_status))
  const categorySample = sample(row => row.supplier_type === '原材料')
  const overdueSample = sample(row => row.followup_overdue)
  const passed = []
  for (const scenario of [
    { key: 'single-stage', label: '全部供应商', secondary: { stage: stageSample.stage }, branches: [{}] },
    { key: 'qualification-stage', label: '资质预警', secondary: { stage: qualificationSample.stage }, branches: ['expired', 'expiring'].map(qualification_status => ({ qualification_status })) },
    { key: 'category-grade', label: '原材料', secondary: { grade: categorySample.grade }, branches: [{ supplier_type: '原材料' }] },
    { key: 'overdue-stage', label: '逾期跟进', secondary: { stage: overdueSample.stage }, branches: [{ overdue: 'true' }] },
  ]) {
    const { label, secondary, branches } = scenario
    await page.locator('.directory-filters').getByRole('button', { name: '重置', exact: true }).click()
    if (label === '原材料') await page.getByLabel('供应类别', { exact: true }).selectOption(label)
    if (label === '资质预警') await page.getByLabel('资质状态', { exact: true }).selectOption('alert')
    if (label === '逾期跟进') await page.getByLabel('逾期跟进', { exact: true }).check()
    await page.waitForFunction(() => document.querySelector('.supplier-panel .table-wrap[aria-busy="false"]'))
    if (secondary.stage) await page.getByLabel('合作阶段', { exact: true }).selectOption(secondary.stage)
    if (secondary.grade) await page.getByLabel('供应商等级', { exact: true }).selectOption(secondary.grade)
    const expected = new Map()
    for (const filter of branches) {
      for (const row of await readSuppliers({ ...filter, ...secondary })) expected.set(row.supplier_code, row)
    }
    const downloaded = page.waitForEvent('download')
    await page.getByRole('button', { name: '导出', exact: true }).click()
    const download = await downloaded
    const stream = await download.createReadStream()
    const chunks = []
    for await (const chunk of stream) chunks.push(chunk)
    const bytes = Buffer.concat(chunks)
    assert(bytes.subarray(0, 3).equals(Buffer.from([0xef, 0xbb, 0xbf])), `${label}: BOM missing`)
    const content = bytes.toString('utf8').replace(/^\uFEFF/u, '')
    const rows = []; let row = []; let cell = ''; let quoted = false
    for (let i = 0; i < content.length; i++) {
      const char = content[i]
      if (char === '"') {
        if (quoted && content[i + 1] === '"') { cell += '"'; i++ } else quoted = !quoted
      } else if (char === ',' && !quoted) { row.push(cell); cell = '' }
      else if ((char === '\r' || char === '\n') && !quoted) {
        if (char === '\r' && content[i + 1] === '\n') i++
        row.push(cell); rows.push(row); row = []; cell = ''
      } else cell += char
    }
    if (cell || row.length) { row.push(cell); rows.push(row) }
    const header = rows.shift()
    const code = header.indexOf('supplier_code')
    assert(rows.length === expected.size, `${label}: exported count differs from authorized filter`)
    assert(new Set(rows.map(value => value[code])).size === rows.length, `${label}: duplicate CSV row`)
    for (const values of rows) {
      assert(values.length === header.length && expected.has(values[code]), `${label}: unexpected row`)
      for (const value of values) assert(!/^[\s\u0000-\u001f\uFEFF\u200b]*[=+@-]/u.test(value), `${label}: unsafe formula cell`)
    }
    await download.saveAs(`output/playwright/export-${scenario.key}.csv`)
    passed.push({ view: label, secondary, rows: rows.length, bom: true, safeCells: true })
  }
  return { passed }
}
