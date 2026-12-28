// Read-only v2 board, sort order and multi-select verification.
async (page) => {
  page.setDefaultTimeout(10000)
  const assert = (condition, message) => { if (!condition) throw new Error(message) }
  const button = name => page.getByRole('button', { name, exact: true })
  const tab = name => page.getByRole('navigation', { name: '供应商工作区' }).getByRole('button', { name, exact: true })
  const boards = page.getByRole('navigation', { name: '供应商板块' })
  const board = name => boards.getByRole('button', { name, exact: true })
  const rows = page.locator('.supplier-table tbody tr')
  const counts = {}
  const pools = {
    admission: ['准入推进中', '资质初审', '打样评测', '商务议价'],
    qualified: ['合格供应商池', '合格准入'],
    risk: ['风险与停用池', '观察整改', '冻结停用'],
  }
  const headers = { 'X-User-Id': 'EMP003', 'X-Client-Source': 'web' }
  async function get(path, params) {
    const url = new URL(path, page.url())
    url.search = new URLSearchParams(params)
    const response = await page.request.get(url.href, { headers })
    assert(response.ok(), `Failed to read ${path}`)
    return response.json()
  }
  async function checkOrder(expected, message) {
    assert((await rows.locator('.mono').allTextContents()).join() === expected.map(row => row.supplier_code).join(), message)
  }
  await page.getByLabel('账号菜单').selectOption('EMP003')
  await tab('供应商总览').click()
  assert((await page.getByRole('navigation', { name: '供应商工作区' }).getByRole('button').allTextContents()).join('|') ===
    '供应商名录|供货与库存台账|供应商总览|审计日志', 'Primary navigation has the wrong modules or order')
  assert(await boards.count() === 0, 'Board navigation shown outside directory')
  const chart = page.getByRole('list', { name: '供应商按合作阶段分布' })
  await chart.getByRole('button', { name: /合格准入/ }).waitFor()
  assert(await chart.getByRole('button').count() === 6, 'Stage chart does not contain exactly six stages')
  assert(await chart.getByText('初次寻源', { exact: true }).count() === 0, 'Legacy stage still in chart')
  assert(await tab('预警总览').count() === 0, 'Legacy alert navigation still visible')
  await chart.getByRole('button', { name: /合格准入/ }).click()
  assert(await board('合格供应商池').getAttribute('aria-current') === 'page', 'Stage bar opens the wrong board')

  assert(await tab('供应商名录').getAttribute('aria-current') === 'page', 'Primary directory tab not selected')
  assert((await boards.getByRole('button').allTextContents()).join('|') === '准入推进中|合格供应商池|风险与停用池',
    'Board navigation has the wrong panels or order')
  await tab('供应商总览').click()
  assert(await boards.count() === 0, 'Board navigation retained outside directory')
  await tab('供应商名录').click()
  assert(await board('合格供应商池').getAttribute('aria-current') === 'page', 'Returning to the directory lost the active board')

  for (const [pool, [label, ...stages]] of Object.entries(pools)) {
    await board(label).click()
    await button('重置').click()
    await page.waitForFunction(() => document.querySelector('.supplier-panel .table-wrap[aria-busy="false"] tr'))
    await rows.first().waitFor()
    const response = await get('/api/suppliers', { pool, page_size: 20 })
    assert(response.items.every(row => stages.includes(row.stage)), 'Wrong stage in board API')
    const times = response.items.map(row => row.last_followup_at || row.created_at)
    assert(times.every((value, index) => !index || value <= times[index - 1]), 'Board is not sorted by latest activity')
    await checkOrder(response.items, `Incorrect visible board for ${label}`)
    counts[pool] = response.total
  }
  await board('准入推进中').click()
  const qualification = page.locator('summary[aria-label="全部资质"]')
  await qualification.click()
  const group = page.getByRole('group', { name: '全部资质', exact: true })
  assert((await group.locator('label').allInnerTexts()).map(value => value.trim()).join('|') ===
    '有效|即将到期|已过期|待完善', 'Wrong qualification order or legacy synthetic status')
  await group.getByRole('checkbox', { name: '即将到期', exact: true }).check()
  await group.getByRole('checkbox', { name: '已过期', exact: true }).check()
  await qualification.click()
  const expected = await get('/api/suppliers', { pool: 'admission', qualification_status: 'expiring,expired', page_size: 20 })
  await checkOrder(expected.items, 'Qualification multi-select differs from API')
  await tab('供货与库存台账').click()
  assert(await boards.count() === 0, 'Inventory shows directory boards')
  const inventory = page.getByRole('table', { name: '库存台账' })
  await inventory.getByRole('row').nth(1).waitFor()
  for (const label of ['供应类别', '二级分类', '合作阶段', '全部资质', '物料状态', '负责人']) {
    assert(await page.locator(`summary[aria-label="${label}"]`).count() === 1, `Missing ledger filter ${label}`)
  }
  await page.locator('summary[aria-label="物料状态"]').click()
  await page.getByRole('checkbox', { name: '正常供货', exact: true }).check()
  await page.getByRole('checkbox', { name: '紧张预警', exact: true }).check()
  await page.locator('summary[aria-label="物料状态"]').click()
  assert(!(await inventory.innerText()).includes('暂停供货'), 'Ledger item status multi-select ignored')
  return { passed: ['six-stage overview, three sorted boards, qualification union and six ledger filters'], counts }
}
