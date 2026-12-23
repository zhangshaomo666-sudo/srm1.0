// Final read-only browser checks; create tests above require disposable fixtures.
async (page) => {
  page.setDefaultTimeout(8000)
  const identity = page.getByLabel('账号菜单')
  await identity.selectOption('EMP003')
  await page.getByRole('button', { name: '详情', exact: true }).first().waitFor()
  const grades = page.getByRole('button', { name: '等级', exact: true })
  await grades.click()
  await page.getByRole('img', { name: '供应商按等级分布环形图' }).waitFor()
  await page.getByRole('button', { name: '类别', exact: true }).click()
  for (const name of ['逾期跟进', '资质临期', '需支持']) {
    const response = page.waitForResponse(r => r.url().includes('/api/suppliers?'))
    await page.getByRole('button', { name, exact: true }).click()
    await response
    if (await page.getByRole('alert').count()) throw new Error(`Quick filter failed: ${name}`)
    await page.getByRole('button', { name: '重置', exact: true }).first().click()
    await page.getByRole('button', { name: '详情', exact: true }).first().waitFor()
  }
  await page.getByRole('button', { name: '详情', exact: true }).first().click()
  let drawer = page.getByRole('dialog', { name: '供应商详情' })
  await drawer.getByRole('button', { name: '编辑档案' }).click()
  await page.getByRole('dialog', { name: '编辑供应商' }).waitFor()
  await page.keyboard.press('Escape')
  await drawer.waitFor()
  await page.keyboard.press('Escape')
  await drawer.waitFor({ state: 'hidden' })
  if (await page.evaluate(() => document.body.style.overflow === 'hidden')) throw new Error('Nested overlay left scroll locked')
  const identityResponse = page.waitForResponse(r => r.url().includes('/api/users'))
  await identity.selectOption('EMP008')
  await identityResponse
  await page.getByRole('button', { name: '详情', exact: true }).first().waitFor()
  if (await page.getByText('预估年采额', { exact: true }).count()) throw new Error('Old identity data remained')
  await page.setViewportSize({ width: 390, height: 844 })
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2)) throw new Error('Mobile layout overflow')
  await page.getByRole('button', { name: '详情', exact: true }).first().click()
  drawer = page.getByRole('dialog', { name: '供应商详情' })
  await drawer.getByRole('tab', { name: '供货目录' }).click()
  if (await page.getByRole('columnheader', { name: '采购底价' }).count()) throw new Error('Mobile inventory unmasked')
  await page.screenshot({ path: 'output/playwright/srm-mobile-inventory.png' })
  await page.keyboard.press('Escape')
  await page.setViewportSize({ width: 1600, height: 1100 })
  return { passed: ['chart dimensions', 'quick filters', 'nested modal scroll restore', 'identity clearing', '390px responsive layout'] }
}
