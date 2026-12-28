// Read-only B2B visual acceptance. Run through Playwright CLI on the workbench.
async (page) => {
  page.setDefaultTimeout(10000)
  const assert = (condition, message) => { if (!condition) throw new Error(message) }
  const account = page.getByLabel('账号菜单', { exact: true })
  const originalAccount = await account.inputValue()
  const originalSize = page.viewportSize()
  const results = []

  async function closeDrawers() {
    while (await page.getByRole('dialog').count()) {
      await page.getByRole('button', { name: '关闭窗口', exact: true }).last().click()
    }
  }

  async function ready(code) {
    await closeDrawers()
    if (await account.inputValue() !== code) {
      const directory = page.waitForResponse(response => response.url().includes('/api/users')
        && response.request().headers()['x-user-id'] === code)
      await account.selectOption(code)
      await directory
    }
    if (code === 'EMP010') {
      await page.getByRole('heading', { name: '审计日志', exact: true }).first().waitFor()
      return
    }
    await page.getByRole('button', { name: '供应商名录', exact: true }).click()
    const directoryButton = page.getByRole('button', { name: '准入推进中', exact: true })
    if (await directoryButton.count()) await directoryButton.click()
    await page.locator('.supplier-table tbody tr').first().waitFor()
    await page.waitForFunction(() => document.querySelector('.table-wrap[aria-busy="false"]'))
  }

  async function geometry() {
    return page.evaluate(() => {
      const root = getComputedStyle(document.documentElement)
      const rect = selector => document.querySelector(selector)?.getBoundingClientRect()
      const nodes = selector => [...document.querySelectorAll(selector)]
      const visible = element => element.getClientRects().length > 0
      const style = element => getComputedStyle(element)
      const expectedTokens = {
        '--canvas': '#F6F4FA', '--surface': '#FFFFFF', '--surface-secondary': '#FAF8FC',
        '--row-hover': '#FAF5FF', '--border': '#EAE6F2', '--control-border': '#E2DCEB', '--text-primary': '#111827',
        '--text': '#374151', '--text-secondary': '#6B7280', '--text-muted': '#9CA3AF',
        '--primary': '#6A1B9A', '--primary-hover': '#581380', '--primary-pressed': '#4A0E6E',
        '--selected': '#F3E8FF', '--group-heading': '#8C82A0',
        '--success': '#15803D', '--warning': '#B45309', '--danger': '#DC2626',
      }
      const incorrectTokens = Object.entries(expectedTokens).filter(([key, expected]) =>
        root.getPropertyValue(key).trim().toLowerCase() !== expected.toLowerCase())
        .map(([key, expected]) => ({ key, expected, actual: root.getPropertyValue(key).trim() }))
      const prohibitedEffects = nodes('body *').filter(visible).flatMap(element => {
        const value = style(element)
        const problems = []
        if (/gradient/i.test(value.backgroundImage)) problems.push('gradient')
        if (value.backdropFilter && value.backdropFilter !== 'none') problems.push('backdrop-filter')
        if (value.boxShadow !== 'none' && !element.closest('[role="dialog"]')) problems.push('box-shadow')
        return problems.length ? [{ element: element.tagName, classes: element.className?.baseVal ?? element.className, problems }] : []
      })
      const oversizeRadii = nodes('.panel, .kpi-grid, .kpi-card, .inline-form, .timeline-card').filter(visible)
        .filter(element => ['borderTopLeftRadius', 'borderTopRightRadius', 'borderBottomLeftRadius', 'borderBottomRightRadius']
          .some(property => parseFloat(style(element)[property]) > 10))
        .map(element => element.className)
      const brand = document.querySelector('.brand img')
      const brandStyle = brand ? style(brand) : null
      return {
        incorrectTokens, prohibitedEffects, oversizeRadii,
        sidebar: rect('.sidebar')?.width,
        topbar: rect('.topbar')?.height,
        navHeight: rect('.module-entry')?.height,
        filterHeights: nodes('.directory-filters > select, .directory-filters > details > summary, .directory-filters > button, .directory-filters > label, .directory-filters .search-field').filter(visible)
          .map(element => ({ element: element.tagName, height: element.getBoundingClientRect().height })),
        filterTops: nodes('.directory-filters > select, .directory-filters > details > summary, .directory-filters > button, .directory-filters > label, .directory-filters .search-field').filter(visible)
          .map(element => Math.round(element.getBoundingClientRect().top)),
        primaryActions: nodes('.supplier-panel-heading .btn-primary').filter(visible).length,
        rowHeights: nodes('.supplier-table tbody tr').map(element => element.getBoundingClientRect().height),
        kpiTops: nodes('.kpi-card').map(element => Math.round(element.getBoundingClientRect().top)),
        kpiIcons: nodes('.kpi-icon').filter(visible).length,
        brandFramed: brandStyle ? brandStyle.backgroundColor !== 'rgba(0, 0, 0, 0)'
          || brandStyle.boxShadow !== 'none' || parseFloat(brandStyle.borderTopWidth) > 0 : false,
      }
    })
  }

  try {
    await page.setViewportSize({ width: 1600, height: 1100 })
    const favicon = await page.locator('link[rel="icon"]').evaluate(element => element.href)
    const iconUrl = new URL(favicon)
    assert(iconUrl.pathname.endsWith('/favicon.png') && iconUrl.searchParams.has('v'), 'Favicon URL needs the Vite asset path and cache version')
    const iconResponse = await page.request.get(favicon)
    assert(iconResponse.ok() && iconResponse.headers()['content-type'].includes('image/png'), 'Favicon request failed')
    assert((await iconResponse.body()).subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])), 'Favicon is not a PNG')
    results.push('versioned PNG favicon served by the browser origin')
    await ready('EMP003')
    const measured = await geometry()
    assert(measured.incorrectTokens.length === 0, `Design token mismatch: ${JSON.stringify(measured.incorrectTokens)}`)
    assert(measured.sidebar === 210, `Sidebar must be 210px, got ${measured.sidebar}`)
    assert(measured.topbar === 52, `Topbar must be 52px, got ${measured.topbar}`)
    assert(measured.navHeight === 40, `Module entry height mismatch: ${measured.navHeight}`)
    assert(measured.filterHeights.every(({ height }) => height >= 32 && height <= 34), `Filter controls are not 32–34px: ${JSON.stringify(measured.filterHeights)}`)
    assert(measured.filterTops.length >= 8 && new Set(measured.filterTops).size <= 2, 'Desktop directory filters must fit within two rows')
    assert(measured.primaryActions === 1, 'Directory toolbar must keep one primary action')
    assert(await page.locator('.category-tabs, .quick-filter-bar, [aria-label="资质筛选"]').count() === 0, 'Duplicate directory navigation controls remained')
    assert(measured.rowHeights.length > 0 && measured.rowHeights.every(height => height >= 42 && height <= 44), `Supplier row density mismatch: ${measured.rowHeights}`)
    assert(new Set(measured.kpiTops).size === 1, 'Desktop KPI metrics must form one horizontal row')
    assert(measured.kpiIcons === 0, 'Decorative KPI icons remain')
    assert(!measured.brandFramed, 'Brand icon is enclosed in a decorative card')
    assert(measured.prohibitedEffects.length === 0, `Prohibited page effect: ${JSON.stringify(measured.prohibitedEffects.slice(0, 8))}`)
    assert(measured.oversizeRadii.length === 0, `Container radius exceeds 10px: ${measured.oversizeRadii}`)
    const sidebar = page.locator('.sidebar')
    const logo = sidebar.getByRole('img', { name: 'TsingWin', exact: true })
    assert(await logo.evaluate(image => image.complete && image.naturalWidth > 0 &&
      Math.abs(image.width / image.height - image.naturalWidth / image.naturalHeight) < .15 && image.src.includes('tsingwin-logo')), 'Official logo is missing or distorted')
    assert(await sidebar.getByRole('button').allTextContents().then(labels => labels.join('').trim()) === '供应商管理', 'Sidebar must have only one module')
    const tabs = page.getByRole('navigation', { name: '供应商工作区' })
    assert((await tabs.getByRole('button').allTextContents()).join('|') === '供应商名录|供货与库存台账|供应商总览|审计日志', 'Workspace tabs missing')
    results.push('official TsingWin logo, one module and two navigation levels')
    for (const width of [1280, 1366, 1440]) {
      await page.setViewportSize({ width, height: 900 })
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2), 'Page overflows at notebook width')
      const actions = await page.locator('.supplier-table tbody .row-actions').first().evaluate(element => {
        const wrap = element.closest('.table-wrap')
        const bounds = wrap.getBoundingClientRect()
        return {
          tableFits: wrap.scrollWidth <= wrap.clientWidth + 1 && wrap.scrollLeft === 0,
          buttons: [...element.querySelectorAll('button')].filter(button => {
            const rect = button.getBoundingClientRect()
            return rect.width > 0 && rect.left >= bounds.left && rect.right <= bounds.right
          }).map(button => button.textContent.trim()),
        }
      })
      assert(actions.tableFits && actions.buttons.join('|') === '详情|编辑', `${width}px directory actions clipped: ${JSON.stringify(actions)}`)
    }
    results.push('full-width Details and Edit actions at 1280px, 1366px and 1440px')
    results.push('single-row KPIs, compact filter controls and 42–44px supplier rows')
    results.push('no gradients, glass, page shadows, decorative KPI icons or oversized corners')

    const amount = '123456789012345.5'
    await page.route('**/api/suppliers/summary', async route => {
      const response = await route.fetch()
      const summary = await response.json()
      await route.fulfill({ response, json: { ...summary, estimated_annual_amount: amount } })
    })
    const button = name => page.getByRole('button', { name, exact: true })
    await button('供应商总览').click()
    await button('刷新').click()
    const amountCard = page.locator('.amount-card')
    await amountCard.getByText('123,456,789,012,345.5', { exact: true }).waitFor()
    for (const width of [390, 1280, 1366, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 })
      assert(await amountCard.evaluate(card => {
        const value = card.querySelector('.kpi-value')
        const bounds = card.getBoundingClientRect()
        const [number, unit] = [...value.children].map(element => {
          const range = document.createRange()
          range.selectNodeContents(element)
          return range.getBoundingClientRect()
        })
        return value.scrollWidth <= value.clientWidth + 1 && number.left >= bounds.left &&
          number.right <= unit.left && unit.right <= bounds.right && unit.height < 24
      }), `Annual amount or unit clipped at ${width}px`)
    }
    const colors = await page.locator('.distribution-legend i').evaluateAll(nodes => nodes.map(node => getComputedStyle(node).backgroundColor))
    assert(colors.length === 6 && new Set(colors).size === 6, 'Supply legend needs six distinct colors')
    assert(await page.getByRole('list', { name: '供应结构图例' }).getByText('硬件设备', { exact: true }).isVisible(), 'Missing hardware legend')
    await page.unroute('**/api/suppliers/summary')
    await button('供应商名录').click()
    for (const width of [390, 1280, 1920]) {
      await page.setViewportSize({ width, height: 900 })
      const dropdown = page.locator('summary[aria-label="负责人"]')
      await dropdown.click()
      const panel = page.getByRole('group', { name: '负责人', exact: true })
      assert(await panel.evaluate(element => {
        const rect = element.getBoundingClientRect()
        const first = element.querySelector('label').getBoundingClientRect()
        return rect.left >= 0 && rect.right <= innerWidth && rect.top >= 0 && rect.bottom <= innerHeight &&
          element.contains(document.elementFromPoint(first.left + 8, first.top + first.height / 2))
      }), `Owner dropdown clipped or obscured at ${width}px`)
      await page.keyboard.press('Escape')
    }
    results.push('large annual amount and unit, distinct chart legend, unclipped dropdowns')

    await page.getByRole('button', { name: '合格供应商池', exact: true }).click()
    await page.getByLabel('搜索供应商', { exact: true }).fill('SUP-2026-0001')
    await page.getByRole('button', { name: '详情', exact: true }).first().click()
    let drawer = page.getByRole('dialog', { name: '供应商详情' })
    await drawer.getByRole('tab', { name: '供货目录' }).click()
    await drawer.locator('.inventory-table tbody tr').first().waitFor()
    const numbers = await drawer.locator('.inventory-table th.numeric, .inventory-table td.numeric').evaluateAll(elements =>
      elements.map(element => ({ alignment: getComputedStyle(element).textAlign, variant: getComputedStyle(element).fontVariantNumeric })))
    assert(numbers.length >= 8, 'Inventory stock/MOQ/delivery/cost columns need numeric classes')
    assert(numbers.every(value => value.alignment === 'right' && value.variant.includes('tabular-nums')), 'Inventory numeric columns must align right and use tabular figures')
    const inventoryRows = await drawer.locator('.inventory-table tbody tr').evaluateAll(elements => elements.map(element => element.getBoundingClientRect().height))
    assert(inventoryRows.every(height => height >= 42 && height <= 44), `Inventory row density mismatch: ${inventoryRows}`)
    assert(await drawer.getByRole('columnheader', { name: '采购底价', exact: true }).count() === 1, 'Procurement cost visibility changed')
    results.push('inventory numeric alignment, tabular figures and compact row density')

    await ready('EMP005')
    assert(await page.getByRole('button', { name: '导出', exact: true }).count() === 0, 'Expert export exposed')
    await page.getByRole('button', { name: '合格供应商池', exact: true }).click()
    await page.getByLabel('搜索供应商', { exact: true }).fill('SUP-2026-0001')
    assert(await page.getByRole('button', { name: '编辑', exact: true }).count() === 0, 'Peer record is editable')
    assert(await page.getByText('预估年采额', { exact: true }).count() === 0, 'Sales annual amount exposed')
    await page.getByRole('button', { name: '详情', exact: true }).first().click()
    drawer = page.getByRole('dialog', { name: '供应商详情' })
    await drawer.getByRole('tab', { name: '供货目录' }).click()
    for (const text of ['采购底价', '结算条款', '年采金额', '联系方式', '内部备注']) assert(!(await drawer.innerText()).includes(text), `Sales field exposed: ${text}`)
    assert(await drawer.getByRole('columnheader', { name: '参考库存', exact: true }).count() === 1, 'Sales stock field missing')
    await closeDrawers()
    results.push('procurement/sales account switching preserves masking and actions')
    return { passed: results, measurements: measured }
  } finally {
    await closeDrawers()
    if (originalSize) await page.setViewportSize(originalSize)
    await ready(originalAccount)
  }
}
