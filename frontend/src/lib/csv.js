// Preserve the server's BOM, field selection and formula protection when
// combining the expiring and expired exports for a qualification warning view.
function parseCsv(text) {
  const rows = []; let row = []; let cell = ''; let quoted = false
  text = text.replace(/^\uFEFF/u, '')
  for (let i = 0; i < text.length; i++) {
    const char = text[i]
    if (char === '"') {
      if (quoted && text[i + 1] === '"') { cell += '"'; i++ }
      else quoted = !quoted
    } else if (char === ',' && !quoted) { row.push(cell); cell = '' }
    else if ((char === '\n' || char === '\r') && !quoted) {
      if (char === '\r' && text[i + 1] === '\n') i++
      row.push(cell); rows.push(row); row = []; cell = ''
    } else cell += char
  }
  if (quoted) throw new Error('导出文件格式异常，请重试')
  if (row.length || cell) { row.push(cell); rows.push(row) }
  return rows
}

export async function combineCsv(blobs) {
  if (blobs.length === 1) return blobs[0]
  const documents = await Promise.all(blobs.map(async blob => parseCsv(await blob.text())))
  const header = documents[0]?.[0]
  if (!header) throw new Error('导出文件为空')
  const keyColumn = header.indexOf('supplier_code')
  if (keyColumn < 0) throw new Error('导出文件缺少供应商编码')
  const rows = [header]; const seen = new Set()
  for (const document of documents) {
    if (JSON.stringify(document[0]) !== JSON.stringify(header)) throw new Error('导出字段不一致，请重试')
    for (const row of document.slice(1)) {
      if (row.length !== header.length) throw new Error('导出文件格式异常，请重试')
      if (!seen.has(row[keyColumn])) { rows.push(row); seen.add(row[keyColumn]) }
    }
  }
  const encoded = rows.map(row => row.map(value => /[",\r\n]/u.test(value) ? `"${value.replaceAll('"', '""')}"` : value).join(',')).join('\r\n')
  return new Blob(['\uFEFF', encoded, '\r\n'], { type: 'text/csv;charset=utf-8' })
}
