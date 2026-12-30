import { dictItem } from './product.js'

const defaults = {
  tab: '供货目录', entity: '物料', code: '物料编码', name: '物料名称', spec: '规格型号',
  stock: '参考库存', moq: '最小起订', timing: '专项交期', cost: '采购底价',
}

export function catalogLabels(type) {
  const attributes = dictItem('category', type)?.attributes
  return { ...defaults, ...attributes?.labels, textTiming: attributes?.timing === 'metric' }
}
