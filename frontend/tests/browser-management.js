// Optional final mutation checks, only on disposable browser fixtures.
async (page) => {
  page.setDefaultTimeout(8000)
  const guard = await page.request.get(new URL('/api/users', page.url()).href, { headers: { 'X-User-Id': 'EMP003', 'X-Client-Source': 'web' } })
  if (guard.headers()['x-srm-test-database'] !== 'ephemeral') throw new Error('Disposable database required')
  if (await page.getByRole('dialog').count()) await page.getByRole('button', { name: '关闭窗口' }).last().click()
  const identity = page.getByLabel('账号菜单')
  if (await identity.inputValue() !== 'EMP002') {
    const ready = page.waitForResponse(response => response.url().includes('/api/users'))
    await identity.selectOption('EMP002')
    await ready
  }
  await page.getByRole('button', { name: '供应商名录', exact: true }).click()
  await page.getByRole('button', { name: '准入推进中', exact: true }).click()
  await page.waitForFunction(() => document.querySelector('.supplier-panel .table-wrap[aria-busy="false"]'))
  await page.getByLabel('搜索供应商').fill('前端验收材料供应商')
  await page.waitForFunction(() => [...document.querySelectorAll('.supplier-table tbody tr')].length > 0 && [...document.querySelectorAll('.supplier-table tbody tr')].every(row => row.textContent.includes('前端验收材料供应商')))
  await page.getByRole('row').filter({ hasText: '前端验收材料供应商' }).first().getByRole('button', { name: '详情', exact: true }).click()
  const drawer = page.getByRole('dialog', { name: '供应商详情' })
  await drawer.getByRole('button', { name: '转派负责' }).click()
  const assignment = drawer.locator('form').filter({ has: page.getByRole('heading', { name: '负责人转派' }) })
  await assignment.getByLabel('采购负责').selectOption('5')
  await assignment.getByRole('button', { name: '保存转派' }).click()
  await assignment.waitFor({ state: 'hidden' })
  await drawer.locator('.detail-grid dd').filter({ hasText: /^AI专家 · 庞$/ }).waitFor()
  await drawer.getByRole('button', { name: '冻结停用', exact: true }).click()
  await drawer.getByRole('button', { name: '确认冻结', exact: true }).click()
  await drawer.locator('.badge').filter({ hasText: /^冻结停用$/ }).waitFor()
  if (await page.getByRole('button', { name: '风险与停用池', exact: true }).getAttribute('aria-current') !== 'page') throw new Error('Freeze did not move the board')
  if (await page.getByRole('button', { name: '供应商名录', exact: true }).getAttribute('aria-current') !== 'page') throw new Error('Freeze lost the active directory')
  await drawer.getByRole('button', { name: '关闭窗口', exact: true }).click()
  return { passed: ['owner reassignment', 'confirmed soft freeze'] }
}
