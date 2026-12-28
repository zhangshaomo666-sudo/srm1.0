async (page) => {
  const assert = (condition, message) => { if (!condition) throw new Error(message) }
  const account = page.getByLabel('账号菜单')
  const names = ['总负责人 · 晟总', '总负责人 · 郭总', '系统管理员', 'AI专家 · 岑', 'AI专家 · 庞', 'AI专家 · 张', 'AI专家 · 马']
  const staff = ['EMP002', 'EMP003', 'EMP010', 'EMP004', 'EMP005', 'EMP006', 'EMP011']
  const options = await account.locator('option').evaluateAll(rows => rows.map(row => [row.value, row.textContent.trim()]))
  assert(options.every(([code, label], index) => code === staff[index] && label === names[index]) &&
    options.length === names.length, 'Wrong account order or label')
  assert(await page.title() === '供应商管理系统', 'Wrong product title')
  assert(await page.locator('.brand').getByRole('img', { name: 'TsingWin', exact: true }).isVisible(), 'Official logo missing')
  for (const [index, code] of staff.entries()) {
    await account.selectOption(code)
    assert((await account.locator('option:checked').textContent()).trim() === names[index], 'Wrong account label')
  }
  const initial = page.viewportSize()
  await page.setViewportSize({ width: 390, height: 844 })
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2), 'Account layout overflows')
  if (initial) await page.setViewportSize(initial)
  await account.selectOption('EMP003')
  const button = name => page.getByRole('button', { name, exact: true })
  const assignable = names.filter(name => name !== '系统管理员')
  await button('供应商名录').click()
  await page.locator('summary[aria-label="负责人"]').click()
  const owners = page.getByRole('group', { name: '负责人', exact: true }).locator('label')
  assert((await owners.allTextContents()).map(name => name.trim()).join('|') === assignable.join('|'), 'Wrong owner filter options')
  await button('新建').click()
  const dialog = page.getByRole('dialog', { name: '新建供应商' })
  assert((await dialog.getByLabel('采购负责人').locator('option').allTextContents()).join('|') === assignable.join('|'),
    'Wrong owner form options')
  assert((await dialog.getByRole('checkbox', { name: /AI专家/ }).all()).length === 4, 'Missing collaborator options')
  await dialog.getByRole('button', { name: '关闭窗口' }).click()
  await button('审计日志').click()
  const operators = page.getByLabel('审计操作人').locator('option')
  assert((await operators.allTextContents()).join('|') === ['全部操作人', ...names].join('|'), 'Wrong audit options')
  return { passed: ['ordered staff labels in accounts, owner filter, forms and audit; branding and mobile layout'] }
}
