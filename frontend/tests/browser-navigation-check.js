// Read-only information architecture and inventory acceptance through the current HTTP API.
async (page) => {
  page.setDefaultTimeout(10000)
  const assert = (condition, message) => { if (!condition) throw new Error(message) }
  const button = name => page.getByRole('button', { name, exact: true })
  const navButton = name => page.locator('.sidebar').getByRole('button', { name, exact: true })
  const account = page.getByLabel('账号菜单', { exact: true })
  const originalAccount = await account.inputValue()
  const originalSize = page.viewportSize()
  const originalCollapsed = await page.locator('.sidebar').evaluate(element => element.classList.contains('is-collapsed'))
  const originalPreference = await page.evaluate(() => localStorage.getItem('srm-sidebar-collapsed'))
  const results = []

  async function closeDrawers() {
    while (await page.getByRole('dialog').count()) await button('关闭窗口').last().click()
  }
  async function expandSidebar() {
    if (await button('展开侧边栏').count()) await button('展开侧边栏').click()
  }
  async function expandTree(name) {
    await expandSidebar()
    if (await navButton(name).getAttribute('aria-expanded') === 'false') await navButton(name).click()
  }
  async function switchUser(code) {
    await closeDrawers()
    if (await account.inputValue() !== code) {
      const response = page.waitForResponse(value => value.url().includes('/api/users') && value.request().headers()['x-user-id'] === code)
      await account.selectOption(code)
      await response
    }
    await expandSidebar()
    if (code !== 'EMP010') {
      await expandTree('供应商名录')
      await navButton('全部供应商').click()
      await page.waitForFunction(() => document.querySelector('.supplier-panel .table-wrap[aria-busy="false"]'))
    } else await page.getByRole('heading', { name: '审计日志', exact: true }).first().waitFor()
  }
  async function readAll(path, code) {
    const items = []
    for (let number = 1; ; number++) {
      const url = new URL(`/api${path}`, page.url())
      url.searchParams.set('page', String(number))
      url.searchParams.set('page_size', '100')
      const response = await page.request.get(url.href, { headers: { 'X-User-Id': code, 'X-Client-Source': 'web' } })
      assert(response.ok(), `Cannot read authorized ${path}: ${response.status()}`)
      const data = await response.json()
      assert(Array.isArray(data.items), `Missing authorized ${path} collection`)
      items.push(...data.items)
      if (items.length >= data.total) return items
    }
  }
  async function checkDirectory(expected, context) {
    await page.getByLabel('每页条数', { exact: true }).selectOption('50')
    await page.waitForFunction(count => Number(document.querySelector('.supplier-panel .pagination > span strong')?.textContent) === count, expected.length)
    const visibleCodes = await page.locator('.supplier-name-text small').allTextContents()
    assert(visibleCodes.length === Math.min(50, expected.length), `${context}: unexpected row count`)
    const allowed = new Set(expected.map(row => row.supplier_code))
    assert(visibleCodes.every(code => allowed.has(code)), `${context}: unexpected supplier escaped the filter`)
    assert(new Set(visibleCodes).size === visibleCodes.length, `${context}: duplicate supplier rows`)
  }
  async function checkInventoryCount(expected, context) {
    await page.waitForFunction(count => Number(document.querySelector('.ledger-pagination > span strong')?.textContent) === count, expected.length)
    assert(await page.locator('.ledger-table tbody tr').count() === Math.min(100, expected.length), `${context}: inventory page count mismatch`)
  }

  try {
    await page.setViewportSize({ width: 1600, height: 1100 })
    await switchUser('EMP003')
    const suppliers = await readAll('/suppliers', 'EMP003')
    const inventory = await readAll('/suppliers/inventory', 'EMP003')
    const totalBadge = () => navButton('全部供应商').locator('.nav-count')
    const total = await totalBadge().innerText()
    assert(Number(total.replaceAll(',', '')) === suppliers.length, 'Sidebar total differs from the authorized supplier scope')
    assert(await page.locator('.group-heading').allTextContents().then(values => values.join('|')) === '工作台|供应资源|系统与合规', 'Sidebar group headings mismatch')
    assert(await navButton('供应商名录').getAttribute('aria-expanded') === 'true', 'Supplier tree should start expanded')
    await navButton('供应商名录').click()
    assert(await navButton('全部供应商').count() === 0, 'Supplier tree did not collapse')
    await navButton('供应商名录').click()
    assert(await navButton('全部供应商').count() === 1, 'Supplier tree did not reopen')
    assert(await navButton('状态视图').count() === 0, 'Removed stage tree remained in navigation')
    assert(await page.locator('.category-tabs, .quick-filter-bar, [aria-label="资质筛选"]').count() === 0, 'Duplicate directory navigation remained')
    results.push('three navigation groups and collapsible supplier tree')

    await navButton('供应总览').click()
    const stageBars = page.getByRole('list', { name: '供应商按合作阶段分布' })
    await stageBars.waitFor()
    assert(await page.locator('.supplier-table, .ledger-table').count() === 0, 'Overview should not contain directory or inventory tables')
    assert(await page.locator('.dashboard-charts').count() === 1, 'Overview charts missing')
    await page.mouse.move(900, 22)
    const backgrounds = await page.locator('.overview-metrics .kpi-card').evaluateAll(cards =>
      cards.map(card => getComputedStyle(card).backgroundColor))
    assert(backgrounds.length === 6 && backgrounds.every(color => color === 'rgb(255, 255, 255)'), 'Overview KPI cards should share the default white surface')
    await page.getByRole('button', { name: '查看合格准入', exact: true }).click()
    await checkDirectory(suppliers.filter(row => row.stage === '合格准入'), 'Overview admission KPI')
    assert(await page.locator('.dashboard-charts').count() === 0, 'Charts consume directory space')
    assert(await page.locator('.directory-metrics .kpi-card').count() === 4, 'Directory compact metrics missing')
    await navButton('供应总览').click()
    const stages = ['初次寻源', '资质初审', '打样评测', '商务议价', '合格准入', '观察整改', '冻结停用']
    const expectedStages = stages.map(stage => [stage, suppliers.filter(row => row.stage === stage).length, '家'].join(' '))
    await stageBars.waitFor()
    assert((await stageBars.getByRole('button').evaluateAll(rows => rows.map(row => row.getAttribute('aria-label')))).join('|') === expectedStages.join('|'), 'Stage bar order or counts differ from the authorized directory')
    const stage = '冻结停用'
    const frozen = stageBars.getByRole('button', { name: expectedStages.at(-1), exact: true })
    const separated = await frozen.evaluate(row => {
      const label = row.querySelector('.stage-name').getBoundingClientRect()
      const bar = row.querySelector('.stage-bar').getBoundingClientRect()
      const count = row.querySelector('.stage-count').getBoundingClientRect()
      return label.right < bar.left && bar.right < count.left && count.right <= row.getBoundingClientRect().right
    })
    assert(separated, 'Frozen stage name, bar and count overlap or clip')
    await frozen.click()
    await page.getByLabel('合作阶段', { exact: true }).waitFor()
    assert(await page.getByLabel('合作阶段', { exact: true }).inputValue() === stage, 'Stage bar click did not select its stage')
    await checkDirectory(suppliers.filter(row => row.stage === stage), 'Stage bar click')
    assert(await navButton('全部供应商').getAttribute('aria-current') === 'page', 'Stage filter should remain in the all-suppliers scope')
    assert((await page.locator('.breadcrumbs').innerText()).replace(/\s+/g, '') === '供应资源/供应商名录/全部供应商', 'Directory breadcrumb should use slash separators')
    results.push('separate overview/directory and KPI navigation')
    results.push('separated stage labels and counts, bar navigation, white KPI defaults and slash breadcrumbs')

    async function checkScopeContext(label, breadcrumb, badges) {
      assert(await navButton(label).getAttribute('aria-current') === 'page', `${label}: secondary filters displaced active navigation`)
      assert(await page.locator('.breadcrumbs').innerText() === breadcrumb, `${label}: secondary filters displaced the breadcrumb`)
      assert(await page.locator('.sidebar .nav-count').allTextContents().then(values => values.join('|')) === badges, `${label}: secondary filters changed scope badges`)
    }
    async function checkReset(label, scopedRows, breadcrumb, badges) {
      await page.locator('.directory-filters').getByRole('button', { name: '重置', exact: true }).click()
      await checkDirectory(scopedRows, `${label}: reset`)
      for (const field of ['搜索供应商', '合作阶段', '供应商等级', '采购负责人']) {
        assert(await page.getByLabel(field, { exact: true }).inputValue() === '', `${label}: reset left ${field}`)
      }
      assert(!(await page.getByLabel('需支持', { exact: true }).isChecked()), `${label}: reset left support filter`)
      await checkScopeContext(label, breadcrumb, badges)
    }
    async function exerciseScope(label, scopedRows) {
      await navButton(label).click()
      await checkDirectory(scopedRows, label)
      assert(scopedRows.length > 0, `${label}: fixture scope is empty`)
      const breadcrumb = await page.locator('.breadcrumbs').innerText()
      const badges = (await page.locator('.sidebar .nav-count').allTextContents()).join('|')
      const sample = scopedRows[0]
      await page.getByLabel('合作阶段', { exact: true }).selectOption(sample.stage)
      await checkDirectory(scopedRows.filter(row => row.stage === sample.stage), `${label}: stage intersection`)
      await checkScopeContext(label, breadcrumb, badges)
      await page.getByLabel('供应商等级', { exact: true }).selectOption(sample.grade)
      await checkDirectory(scopedRows.filter(row => row.stage === sample.stage && row.grade === sample.grade), `${label}: stage/grade intersection`)
      await page.getByLabel('采购负责人', { exact: true }).selectOption(String(sample.owner_id))
      await checkDirectory(scopedRows.filter(row => row.stage === sample.stage && row.grade === sample.grade && row.owner_id === sample.owner_id), `${label}: owner intersection`)
      await page.getByLabel('搜索供应商', { exact: true }).fill(sample.supplier_code)
      await checkDirectory([sample], `${label}: keyword intersection`)
      await checkScopeContext(label, breadcrumb, badges)
      await checkReset(label, scopedRows, breadcrumb, badges)
      await page.getByLabel('需支持', { exact: true }).check()
      await checkDirectory(scopedRows.filter(row => row.need_support), `${label}: support intersection`)
      await checkScopeContext(label, breadcrumb, badges)
      await checkReset(label, scopedRows, breadcrumb, badges)
    }
    for (const type of ['原材料', '代工生产', '物流仓储', '耗材辅料', '服务外包']) {
      await exerciseScope(type, suppliers.filter(row => row.supplier_type === type))
      assert((await page.locator('.breadcrumbs').innerText()).includes(type), `${type}: breadcrumb missing category`)
      assert(await totalBadge().innerText() === total, 'Global sidebar total changed with category filtering')
    }
    results.push('five category scopes with immediate keyword/stage/grade/owner/support intersection and scope-preserving reset')

    const qualification = suppliers.filter(row => ['expired', 'expiring'].includes(row.qualification_status))
    await exerciseScope('资质预警', qualification)
    assert(Number((await navButton('资质预警').locator('.nav-count').innerText()).replaceAll(',', '')) === qualification.length, 'Qualification badge mismatch')
    await exerciseScope('逾期跟进', suppliers.filter(row => row.followup_overdue))
    await exerciseScope('全部供应商', suppliers)
    results.push('qualification union and overdue scopes preserve navigation, breadcrumbs and badge counts through secondary filters')

    await navButton('供货与库存台账').click()
    await page.waitForFunction(() => document.querySelector('.ledger-panel .table-wrap[aria-busy="false"]'))
    await page.getByLabel('库存每页条数').selectOption('100')
    await checkInventoryCount(inventory, 'Procurement inventory')
    const ledgerGeometry = await page.locator('.ledger-table').evaluate(table => ({
      rows: [...table.querySelectorAll('tbody tr')].map(row => row.getBoundingClientRect().height),
      numeric: [...table.querySelectorAll('th.numeric, td.numeric')].map(cell => ({ align: getComputedStyle(cell).textAlign, variant: getComputedStyle(cell).fontVariantNumeric })),
    }))
    assert(ledgerGeometry.rows.length > 0 && ledgerGeometry.rows.every(height => height >= 42 && height <= 44), `Ledger density mismatch: ${ledgerGeometry.rows}`)
    assert(ledgerGeometry.numeric.length > 0 && ledgerGeometry.numeric.every(value => value.align === 'right' && value.variant.includes('tabular-nums')), 'Ledger numeric columns must align right and use tabular figures')
    assert(await page.locator('.ledger-table').getByRole('columnheader', { name: '采购底价', exact: true }).count() === 1, 'Procurement inventory cost missing')
    assert(await page.locator('.supplier-table, .dashboard-charts').count() === 0, 'Inventory view is mixed with other views')
    await navButton('低库存预警').click()
    const tight = inventory.filter(row => row.status === '紧张预警')
    await checkInventoryCount(tight, 'Low inventory shortcut')
    assert(await page.getByLabel('仅看紧张').count() === 0 && await page.getByLabel('清除库存紧张筛选').count() === 0, 'Duplicate inventory navigation remained')
    assert(await page.locator('.ledger-table tbody tr').count() === await page.locator('.ledger-status.is-warning').count(), 'Normal stock escaped the warning filter')
    assert(Number((await navButton('低库存预警').locator('.nav-count').innerText()).replaceAll(',', '')) === tight.length, 'Low inventory badge mismatch')
    await page.getByLabel('搜索库存').fill(tight[0].sku_code)
    await checkInventoryCount(tight.filter(row => [row.sku_code, row.item_name, row.spec, row.supplier_name, row.supplier_code].some(value => typeof value === 'string' && value.toLowerCase().includes(tight[0].sku_code.toLowerCase()))), 'Low-stock SKU intersection')
    await page.locator('.ledger-filters').getByRole('button', { name: '重置', exact: true }).click()
    await checkInventoryCount(tight, 'Low-stock scope-preserving reset')
    assert(await navButton('低库存预警').getAttribute('aria-current') === 'page', 'Inventory reset displaced the low-stock scope')
    assert((await page.locator('.breadcrumbs').innerText()).includes('低库存预警'), 'Inventory reset displaced the low-stock breadcrumb')
    await navButton('供货与库存台账').click()
    await checkInventoryCount(inventory, 'Full inventory scope')
    await page.getByLabel('搜索库存').fill('SKU-A100')
    const skuInventory = inventory.filter(row => [row.sku_code, row.item_name, row.spec, row.supplier_name, row.supplier_code].some(value => typeof value === 'string' && value.toLowerCase().includes('sku-a100')))
    await checkInventoryCount(skuInventory, 'SKU search')
    assert(skuInventory.length > 0, 'SKU-A100 fixture missing')
    const supplierCode = await page.locator('.ledger-supplier .mono').first().innerText()
    await page.locator('.ledger-supplier').first().click()
    await page.getByRole('dialog', { name: '供应商详情' }).getByText(supplierCode, { exact: true }).waitFor()
    await closeDrawers()
    results.push('complete HTTP inventory, low-stock filtering, SKU search and supplier drawer')
    results.push('42–44px ledger rows and right-aligned tabular numbers')

    await switchUser('EMP008')
    const salesSuppliers = await readAll('/suppliers', 'EMP008')
    assert(salesSuppliers.some(row => row.supplier_code === 'SUP-2026-0001' && row.supplier_name === '华东恒瑞原料有限公司'), 'Updated supplier name missing from sales directory')
    await page.getByLabel('每页条数', { exact: true }).selectOption('50')
    const pagedCodes = []
    for (let start = 0; start < salesSuppliers.length; start += 50) {
      if (start) await page.locator('.supplier-panel').getByRole('button', { name: '下一页', exact: true }).click()
      pagedCodes.push(...await page.locator('.supplier-name-text small').allTextContents())
    }
    assert(pagedCodes.join('|') === salesSuppliers.map(row => row.supplier_code).join('|'), 'Directory pagination omitted, repeated or reordered authorized suppliers')
    results.push('all authorized supplier pages without missing or duplicate records')
    const salesInventory = await readAll('/suppliers/inventory', 'EMP008')
    assert(salesInventory.every(row => !Object.hasOwn(row, 'unit_cost')), 'Sales HTTP response exposes cost')
    await navButton('供货与库存台账').click()
    await page.waitForFunction(() => document.querySelector('.ledger-panel .table-wrap[aria-busy="false"]'))
    await page.getByLabel('库存每页条数').selectOption('100')
    await checkInventoryCount(salesInventory, 'Sales inventory')
    assert(await page.locator('.ledger-table').getByRole('columnheader', { name: '采购底价', exact: true }).count() === 0, 'Sales inventory exposes cost column')
    for (const header of ['可用库存', '起订量', '交期天数']) assert(await page.locator('.ledger-table').getByRole('columnheader', { name: header, exact: true }).count() === 1, `Sales inventory missing ${header}`)
    assert(await button('新建').count() === 0 && await button('导出').count() === 0 && await navButton('审计日志').count() === 0, 'Sales action or audit scope widened')
    await page.getByLabel('搜索库存').fill('SKU-A100')
    await checkInventoryCount(salesInventory.filter(row => [row.sku_code, row.item_name, row.spec, row.supplier_name, row.supplier_code].some(value => typeof value === 'string' && value.toLowerCase().includes('sku-a100'))), 'Sales SKU search')
    results.push('procurement/sales inventory scope and cost masking')

    await page.setViewportSize({ width: 1280, height: 420 })
    await page.locator('.main-nav').evaluate(nav => { nav.scrollTop = nav.scrollHeight })
    const collapse = button('收起侧边栏')
    const footerAtBottom = await collapse.evaluate(element => {
      const rect = element.getBoundingClientRect()
      return rect.top >= 0 && rect.bottom <= innerHeight && innerHeight - rect.bottom <= 12
    })
    assert(footerAtBottom, 'Collapse button must stay visible at the viewport bottom when sidebar navigation scrolls')
    await collapse.click()
    await page.setViewportSize({ width: 1600, height: 1100 })
    assert(await page.locator('.sidebar').evaluate(element => element.getBoundingClientRect().width) === 60, 'Collapsed sidebar must be 60px')
    assert((await navButton('低库存预警').getAttribute('title')).startsWith('低库存预警'), 'Collapsed warning tooltip missing')
    await navButton('供应商名录').click()
    await page.getByRole('menu', { name: '供应商名录', exact: true }).waitFor()
    await page.getByRole('menuitem', { name: '原材料', exact: true }).click()
    assert(await page.getByRole('menu').count() === 0, 'Collapsed flyout did not dismiss after navigation')
    assert((await page.locator('.breadcrumbs').innerText()).includes('原材料'), 'Collapsed flyout did not navigate')
    await button('展开侧边栏').click()
    const expandedWidth = await page.locator('.sidebar').evaluate(element => element.getBoundingClientRect().width)
    assert(expandedWidth >= 228 && expandedWidth <= 240, 'Expanded sidebar width mismatch')
    await switchUser('EMP010')
    assert(await navButton('全部供应商').count() === 0 && await navButton('供货与库存台账').count() === 0, 'Administrator business navigation exposed')
    assert(await navButton('审计日志').count() === 1, 'Administrator audit navigation missing')
    results.push('60px collapse, tooltip, flyout, restore and audit-only administrator')
    return { passed: results, scopedCounts: { procurementSuppliers: suppliers.length, salesSuppliers: salesSuppliers.length, procurementInventory: inventory.length, salesInventory: salesInventory.length, qualification: qualification.length, lowStock: tight.length } }
  } finally {
    await closeDrawers()
    if (originalSize) await page.setViewportSize(originalSize)
    await switchUser(originalAccount)
    const nowCollapsed = await page.locator('.sidebar').evaluate(element => element.classList.contains('is-collapsed'))
    if (nowCollapsed !== originalCollapsed) await button(originalCollapsed ? '收起侧边栏' : '展开侧边栏').click()
    await page.evaluate(value => value === null ? localStorage.removeItem('srm-sidebar-collapsed') : localStorage.setItem('srm-sidebar-collapsed', value), originalPreference)
  }
}
