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
    const expand = page.getByRole('button', { name: '展开侧边栏', exact: true })
    if (await expand.count()) await expand.click()
    const tree = page.locator('.sidebar').getByRole('button', { name: '供应商名录', exact: true })
    if (await tree.getAttribute('aria-expanded') === 'false') await tree.click()
    const directoryButton = page.getByRole('button', { name: '全部供应商', exact: true })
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
      const brand = document.querySelector('.brand-mark')
      const brandStyle = brand ? style(brand) : null
      return {
        incorrectTokens, prohibitedEffects, oversizeRadii,
        sidebar: rect('.sidebar')?.width,
        topbar: rect('.topbar')?.height,
        navHeights: nodes('.nav-item').filter(visible).map(element => element.getBoundingClientRect().height),
        filterHeights: nodes('.directory-filters > select, .directory-filters > button, .directory-filters > label, .directory-filters .search-field').filter(visible)
          .map(element => ({ element: element.tagName, height: element.getBoundingClientRect().height })),
        filterTops: nodes('.directory-filters > select, .directory-filters > button, .directory-filters > label, .directory-filters .search-field').filter(visible)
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
    assert(iconUrl.pathname.endsWith('/favicon.svg') && iconUrl.searchParams.has('v'), 'Favicon URL needs the Vite asset path and cache version')
    const iconResponse = await page.request.get(favicon)
    assert(iconResponse.ok() && iconResponse.headers()['content-type'].includes('image/svg+xml'), 'Favicon request failed')
    assert((await iconResponse.text()).includes('fill="#6A1B9A"'), 'Favicon does not use TsingWin purple')
    results.push('versioned purple SVG favicon served by the browser origin')
    await ready('EMP003')
    const measured = await geometry()
    assert(measured.incorrectTokens.length === 0, `Design token mismatch: ${JSON.stringify(measured.incorrectTokens)}`)
    assert(measured.sidebar >= 228 && measured.sidebar <= 240, `Sidebar must be 228–240px, got ${measured.sidebar}`)
    assert(measured.topbar === 52, `Topbar must be 52px, got ${measured.topbar}`)
    assert(measured.navHeights.every(height => height >= 34 && height <= 36), `Navigation height mismatch: ${measured.navHeights}`)
    assert(measured.filterHeights.every(({ height }) => height >= 32 && height <= 34), `Filter controls are not 32–34px: ${JSON.stringify(measured.filterHeights)}`)
    assert(measured.filterTops.length >= 5 && new Set(measured.filterTops).size === 1, `Desktop directory toolbar must form one row: ${measured.filterTops}`)
    assert(measured.primaryActions === 1, 'Directory toolbar must keep one primary action')
    assert(await page.locator('.category-tabs, .quick-filter-bar, [aria-label="资质筛选"]').count() === 0, 'Duplicate directory navigation controls remained')
    assert(measured.rowHeights.length > 0 && measured.rowHeights.every(height => height >= 42 && height <= 44), `Supplier row density mismatch: ${measured.rowHeights}`)
    assert(new Set(measured.kpiTops).size === 1, 'Desktop KPI metrics must form one horizontal row')
    assert(measured.kpiIcons === 0, 'Decorative KPI icons remain')
    assert(!measured.brandFramed, 'Brand icon is enclosed in a decorative card')
    assert(measured.prohibitedEffects.length === 0, `Prohibited page effect: ${JSON.stringify(measured.prohibitedEffects.slice(0, 8))}`)
    assert(measured.oversizeRadii.length === 0, `Container radius exceeds 10px: ${measured.oversizeRadii}`)
    const sidebar = page.locator('.sidebar')
    assert(await sidebar.getByText('TsingWin', { exact: true }).isVisible(), 'TsingWin wordmark missing')
    const colors = element => [getComputedStyle(element).backgroundColor, getComputedStyle(element).color]
    const child = sidebar.getByRole('button', { name: '全部供应商', exact: true })
    await page.waitForFunction(() => getComputedStyle(document.querySelector('.nav-child[aria-current="page"]')).backgroundColor === 'rgb(243, 232, 255)')
    assert((await child.evaluate(colors)).join('|') === 'rgb(243, 232, 255)|rgb(106, 27, 154)', 'Selected category color mismatch')
    const overview = sidebar.getByRole('button', { name: '供应总览', exact: true })
    await overview.click()
    await page.mouse.move(700, 20)
    await page.waitForFunction(() => getComputedStyle(document.querySelector('.nav-item[aria-current="page"]')).backgroundColor === 'rgb(106, 27, 154)')
    assert((await overview.evaluate(colors)).join('|') === 'rgb(106, 27, 154)|rgb(255, 255, 255)', 'Selected top-level item color mismatch')
    await child.click()
    results.push('TsingWin design tokens, branding and two selected navigation states')
    for (const width of [1280, 1366, 1440]) {
      await page.setViewportSize({ width, height: 900 })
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
    results.push('single-row KPI metrics and filter toolbar, compact controls and 42–44px supplier rows')
    results.push('no gradients, glass, page shadows, decorative KPI icons or oversized corners')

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

    await ready('EMP008')
    for (const name of ['新建', '导出', '编辑']) assert(await page.getByRole('button', { name, exact: true }).count() === 0, `Sales action exposed: ${name}`)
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
