// Read-only presentation checks. This script may run against the normal service.
async (page) => {
  page.setDefaultTimeout(10000)
  const assert = (condition, message) => { if (!condition) throw new Error(message) }
  const account = page.getByLabel('账号菜单', { exact: true })
  const originalAccount = await account.inputValue()
  const originalSize = page.viewportSize()
  const results = []
  const forbiddenCopy = /演示|模拟|\bdemo\b|测试账号|示例数据|双系统|独立|当前身份|已按权限脱敏|AI\s*不可操作|当前角色可见范围|数据按当前身份权限展示/i

  async function ready(code) {
    if (await account.inputValue() !== code) {
      const directory = page.waitForResponse(response => response.url().includes('/api/users')
        && response.request().headers()['x-user-id'] === code)
      await account.selectOption(code)
      await directory
    }
    if (code === 'EMP010') {
      await page.getByRole('heading', { name: '审计日志', exact: true }).first().waitFor()
    } else {
      await page.getByRole('button', { name: '供应商名录', exact: true }).click()
      await page.locator('.supplier-table tbody tr').first().waitFor()
      await page.waitForFunction(() => document.querySelector('.table-wrap[aria-busy="false"]'))
    }
  }

  function staticText() {
    return page.locator('.sidebar, .topbar, .page-heading, .kpi-grid, .dashboard-charts, .page-footer').allTextContents()
  }

  try {
    assert(await page.title() === '供应商管理系统', 'Browser title is not the formal product name')
    assert(await page.locator('.brand').getByRole('img', { name: 'TsingWin', exact: true }).isVisible(), 'Official TsingWin logo is missing')
    assert(await page.getByRole('navigation', { name: '业务模块' }).getByRole('button', { name: '供应商管理', exact: true }).isVisible(), 'Product module is missing')
    const accountOptions = await account.locator('option').allTextContents()
    assert(accountOptions.length === 7, 'Account menu must contain only the seven active roles')
    assert(accountOptions.every(text => !forbiddenCopy.test(text) && !/EMP\d+/i.test(text)), 'Account menu exposes legacy labels or internal codes')
    results.push('formal title, product brand and account labels')

    for (const code of ['EMP002', 'EMP003', 'EMP004', 'EMP005', 'EMP006', 'EMP008', 'EMP010']) {
      await ready(code)
      const copy = (await staticText()).join('\n')
      assert(!forbiddenCopy.test(copy), `Legacy presentation copy remained for ${code}`)
      assert(await page.locator('.demo-badge, .header-divider, .scope-chip, .list-scope').count() === 0, 'Removed badges or scope annotations remained')
      const button = name => page.getByRole('button', { name, exact: true })
      assert((await account.locator('option:checked').textContent()).includes('·'), 'Current account must show name and role')
      if (['EMP002', 'EMP003'].includes(code)) {
        assert(await button('新建').count() === 1 && await button('导出').count() === 1, 'Manager actions changed')
        const owners = await page.getByLabel('采购负责人').locator('option').allTextContents()
        assert(owners.join('|') === '全部负责人|周采购总监|采购员甲|采购员乙', 'Manager owner filter is incomplete')
        await button('供应总览').click()
        assert(await page.getByText('预估年采额', { exact: true }).count() === 1, 'Manager amount KPI missing')
      } else if (code === 'EMP008' || code === 'EMP006') {
        assert(await button('新建').count() === 0 && await button('导出').count() === 0, 'Read-only actions changed')
        assert(await page.getByText('预估年采额', { exact: true }).count() === 0, 'Restricted amount KPI exposed')
      } else if (['EMP004', 'EMP005'].includes(code)) {
        assert(await button('新建').count() === 1 && await button('导出').count() === 0, 'Buyer actions changed')
        const owners = await page.getByLabel('采购负责人').locator('option').allTextContents()
        assert(owners.join('|') === `全部负责人|${code === 'EMP004' ? '采购员甲' : '采购员乙'}`, 'Buyer owner filter exposes peers')
      } else {
        assert(await button('供应商名录').count() === 0 && await button('新建').count() === 0, 'Administrator business actions exposed')
      }
    }
    results.push('seven active accounts, scoped owner filters and role controls')

    await ready('EMP008')
    await page.setViewportSize({ width: 390, height: 844 })
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2), 'Account layout overflows on narrow screens')
    assert(!forbiddenCopy.test((await staticText()).join('\n')), 'Legacy copy remained in narrow layout')
    results.push('390px account layout and static copy')
    return { passed: results }
  } finally {
    if (originalSize) await page.setViewportSize(originalSize)
    await ready(originalAccount)
  }
}
