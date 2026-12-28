// Verify four expert accounts, administrator scope and leadership parity.
async (page) => {
  page.setDefaultTimeout(10000)
  const button = name => page.getByRole('button', { name, exact: true })
  const assert = (condition, message) => { if (!condition) throw new Error(message) }
  const account = page.getByLabel('账号菜单')
  const drawer = page.getByRole('dialog', { name: '供应商详情' })
  async function open(board, code) {
    await button('供应商名录').click()
    await button(board).click()
    await page.getByLabel('搜索供应商', { exact: true }).fill(code)
    const row = page.locator('.supplier-table tbody tr').filter({ hasText: code })
    await row.getByRole('button', { name: '详情', exact: true }).click()
    await drawer.getByText(code, { exact: true }).waitFor()
  }
  async function close() { await drawer.getByRole('button', { name: '关闭窗口', exact: true }).click() }
  async function switchTo(code) {
    if (await drawer.count()) await close()
    await account.selectOption(code)
    await button('供应商总览').waitFor()
  }
  for (const code of ['EMP004', 'EMP005', 'EMP006', 'EMP011']) {
    await switchTo(code)
    await open('合格供应商池', 'SUP-2026-0001')
    const owner = code === 'EMP004'
    assert((await drawer.getByRole('tab', { name: '附件', exact: true }).count() === 1) === owner, code + ' attachment scope')
    assert((await drawer.getByRole('button', { name: '编辑档案', exact: true }).count() === 1) === owner, code + ' edit scope')
    await drawer.getByRole('tab', { name: '供货目录' }).click()
    for (const text of ['采购底价', '结算条款', '年采金额', '联系方式', '内部备注']) {
      assert((await drawer.innerText()).includes(text) === owner, code + ' sensitive field ' + text)
    }
    assert(await drawer.getByRole('button', { name: '转派负责', exact: true }).count() === 0, 'Expert can assign')
    assert(await drawer.getByRole('button', { name: '冻结停用', exact: true }).count() === 0, 'Expert can freeze')
    assert(await button('审计日志').count() === 0, 'Expert can open audits')
  }
  await switchTo('EMP010')
  await button('供应商名录').click()
  assert(await button('准入推进中').count() === 0, 'Admin can open admission board')
  await open('合格供应商池', 'SUP-2026-0001')
  assert((await drawer.innerText()).includes('联系方式'), 'Admin cannot see contact')
  assert(await drawer.getByRole('button', { name: '新增跟进', exact: true }).count() === 1, 'Admin follow-up missing')
  assert(await drawer.getByRole('tab', { name: '附件', exact: true }).count() === 1, 'Admin attachments missing')
  assert(await drawer.getByRole('button', { name: '编辑档案', exact: true }).count() === 0, 'Admin can edit master')
  await drawer.getByRole('tab', { name: '供货目录' }).click()
  assert(await drawer.getByRole('columnheader', { name: '采购底价', exact: true }).count() === 1, 'Admin cost hidden')
  await close()
  await button('审计日志').click()
  await page.getByRole('heading', { name: '审计日志', exact: true }).last().waitFor()
  for (const code of ['EMP002', 'EMP003']) {
    await switchTo(code)
    await open('合格供应商池', 'SUP-2026-0001')
    for (const action of ['转派负责', '冻结停用', '编辑档案']) {
      assert(await drawer.getByRole('button', { name: action, exact: true }).count() === 1, code + ' missing ' + action)
    }
    assert(await button('审计日志').count() === 1, code + ' cannot open audits')
  }
  await close()
  return { passed: ['expert shared access and owner isolation', 'post-admission administrator rights', 'same permissions for both leads'] }
}
