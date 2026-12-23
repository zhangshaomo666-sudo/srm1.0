// Verify scoped CSV exports using the server's authorized rows and safe cells.
async (page) => {
  page.setDefaultTimeout(10000)
  const assert = (value, message) => { if (!value) throw new Error(message) }
  const nav = name => page.locator('.sidebar').getByRole('button', { name, exact: true })
  const account = page.getByLabel('账号菜单')
  if (await account.inputValue() !== 'EMP003') {
    const ready = page.waitForResponse(response => response.url().includes('/api/users') && response.request().headers()['x-user-id'] === 'EMP003')
    await account.selectOption('EMP003'); await ready
  }
  if (await page.getByRole('dialog').count()) await page.getByRole('button', { name: '关闭窗口', exact: true }).last().click()
  if (await nav('展开侧边栏').count()) await nav('展开侧边栏').click()
  if (await nav('供应商名录').getAttribute('aria-expanded') === 'false') await nav('供应商名录').click()
  const sourceUrl = new URL('/api/suppliers?page=1&page_size=100', page.url())
  const source = await page.request.get(sourceUrl.href, { headers: { 'X-User-Id': 'EMP003', 'X-Client-Source': 'web' } })
  assert(source.ok(), 'Cannot load authorized export fixtures')
  const sourceData = await source.json()
  assert(sourceData.total <= 100, 'Export fixture exceeds one source page')
  const sample = predicate => {
    const row = sourceData.items.find(predicate)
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
    await nav(label).click()
    await page.waitForFunction(() => document.querySelector('.supplier-panel .table-wrap[aria-busy="false"]'))
    if (secondary.stage) await page.getByLabel('合作阶段', { exact: true }).selectOption(secondary.stage)
    if (secondary.grade) await page.getByLabel('供应商等级', { exact: true }).selectOption(secondary.grade)
    assert(await nav(label).getAttribute('aria-current') === 'page', `${label}: export secondary filter displaced scope`)
    const expected = new Map()
    for (const filter of branches) {
      const url = new URL('/api/suppliers', page.url())
      url.search = new URLSearchParams({ ...filter, ...secondary, page: '1', page_size: '100' }).toString()
      const response = await page.request.get(url.href, { headers: { 'X-User-Id': 'EMP003', 'X-Client-Source': 'web' } })
      assert(response.ok(), `${label}: source request failed`)
      const data = await response.json()
      assert(data.total <= 100, 'Export fixture exceeds one source page')
      for (const row of data.items) expected.set(row.supplier_code, row)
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
