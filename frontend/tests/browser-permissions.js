// Playwright CLI regression for identities, filtering, pagination and CSV.
async (page) => {
  page.setDefaultTimeout(8000)
  const guard = await page.request.get(new URL('/api/users', page.url()).href, { headers: { 'X-User-Id': 'EMP003', 'X-Client-Source': 'web' } })
  if (guard.headers()['x-srm-test-database'] !== 'ephemeral') throw new Error('Disposable database required')
  const results = []
  const button = name => page.getByRole('button', { name, exact: true })
  const assert = (condition, message) => { if (!condition) throw new Error(message) }
  async function switchUser(code) {
    if (await page.getByRole('dialog').count()) await page.getByRole('button', { name: '关闭窗口' }).last().click()
    if (await page.getByLabel('账号菜单').inputValue() !== code) {
      const next = page.waitForResponse(response => response.url().includes('/api/users') && response.request().headers()['x-user-id'] === code)
      await page.getByLabel('账号菜单').selectOption(code)
      await next
    }
    if (code !== 'EMP010') {
      await button('供应商名录').click()
      await page.waitForFunction(() => document.querySelector('.supplier-panel .table-wrap[aria-busy="false"]'))
      await button('详情').first().waitFor()
    } else await page.getByRole('heading', { name: '审计日志', exact: true }).first().waitFor()
  }
  async function open(code) {
    const row = page.getByRole('row').filter({ hasText: code })
    await row.getByRole('button', { name: '详情', exact: true }).click()
    const drawer = page.getByRole('dialog', { name: '供应商详情' })
    await drawer.getByText(code, { exact: true }).waitFor()
    return drawer
  }

  await switchUser('EMP008')
  assert(await button('新建').count() === 0 && await button('导出').count() === 0 && await button('编辑').count() === 0, 'Sales write/export controls exposed')
  assert(await page.getByText('预估年采额', { exact: true }).count() === 0, 'Sales annual amount exposed')
  assert(await button('审计日志').count() === 0, 'Sales audit control exposed')
  let drawer = await open('SUP-2026-0001')
  assert(await drawer.getByRole('tab', { name: '附件', exact: true }).count() === 0, 'Sales attachment access exposed')
  await drawer.getByRole('tab', { name: '供货目录' }).click()
  assert(await drawer.getByRole('columnheader', { name: '参考库存' }).count() === 1, 'Sales stock missing')
  for (const text of ['采购底价', '结算条款', '年采金额', '联系方式', '内部备注']) assert(!(await drawer.innerText()).includes(text), `Sales field exposed: ${text}`)
  assert(await drawer.getByRole('button', { name: '编辑' }).count() === 0, 'Sales item edit control exposed')
  results.push('sales data masking and read-only controls')

  await switchUser('EMP006')
  assert(await button('新建').count() === 0 && await button('导出').count() === 0, 'Support write controls exposed')
  drawer = await open('SUP-2026-0001')
  assert(await drawer.getByRole('button', { name: '新增跟进' }).count() === 1, 'Support feedback missing')
  assert(await drawer.getByRole('button', { name: '编辑档案' }).count() === 0, 'Support edit exposed')
  results.push('assigned support feedback scope')

  await switchUser('EMP004')
  drawer = await open('SUP-2026-0002')
  assert(await drawer.getByRole('button', { name: '新增跟进' }).count() === 1, 'Collaborative followup missing')
  assert(await drawer.getByRole('button', { name: '编辑档案' }).count() === 0, 'Collaborative edit exposed')
  assert(!(await drawer.innerText()).includes('联系方式'), 'Collaborator contact exposed')
  await drawer.getByRole('button', { name: '关闭窗口' }).click()
  drawer = await open('SUP-2026-0001')
  assert(await drawer.getByRole('button', { name: '编辑档案' }).count() === 1, 'Owner edit missing')
  assert(await drawer.getByRole('button', { name: '冻结停用' }).count() === 0, 'Buyer freeze exposed')
  results.push('buyer own/collaborator boundaries')

  await switchUser('EMP005')
  drawer = await open('SUP-2026-0001')
  assert(await drawer.getByRole('button', { name: '编辑档案' }).count() === 0, 'Buyer B can edit a collaborator supplier')
  assert(!(await drawer.innerText()).includes('联系方式'), 'Buyer B can see collaborator contact')
  await drawer.getByRole('button', { name: '关闭窗口' }).click()
  drawer = await open('SUP-2026-0002')
  assert(await drawer.getByRole('button', { name: '编辑档案' }).count() === 1, 'Buyer B cannot edit own supplier')
  assert(await drawer.getByRole('button', { name: '转派负责' }).count() === 0, 'Buyer B can reassign')
  await switchUser('EMP002')
  assert(await button('新建').count() === 1 && await button('导出').count() === 1, 'Company leader permissions mismatch')
  drawer = await open('SUP-2026-0001')
  assert(await drawer.getByRole('button', { name: '冻结停用' }).count() === 1, 'Company leader freeze missing')
  assert(await drawer.getByRole('button', { name: '编辑档案' }).count() === 1, 'Company leader edit missing')
  results.push('same-department buyer isolation and company leader controls')

  await switchUser('EMP010')
  assert(await button('供应商名录').count() === 0 && await button('新建').count() === 0, 'Admin business UI exposed')
  assert(await page.getByRole('heading', { name: '审计日志', exact: true }).count() > 0, 'Admin audit missing')
  results.push('administrator audit-only view')

  await switchUser('EMP003')
  await page.getByLabel('供应类别', { exact: true }).selectOption('原材料')
  assert((await page.locator('.supplier-table tbody tr').count()) > 0, 'Category results missing')
  await button('重置').click()
  await page.getByLabel('搜索供应商').fill('不存在的验收供应商')
  await page.getByText('暂无匹配供应商', { exact: true }).waitFor()
  await button('重置').first().click()
  await button('详情').first().waitFor()
  assert(await page.getByLabel('供应类别', { exact: true }).inputValue() === '', 'Reset left category filter')
  await button('下一页').click()
  await page.waitForFunction(() => !document.querySelector('[aria-label="上一页"]').disabled)
  assert(await button('上一页').isEnabled(), 'Pagination did not advance')
  const downloadEvent = page.waitForEvent('download')
  await button('导出').click()
  const download = await downloadEvent
  await download.saveAs('output/playwright/srm-export.csv')
  results.push('category/filter/reset/pagination/CSV')
  return { passed: results, download: download.suggestedFilename() }
}
