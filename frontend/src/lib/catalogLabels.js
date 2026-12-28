const materials = {
  tab: '供货目录', entity: '物料', code: '物料编码', name: '物料名称', spec: '规格型号',
  stock: '参考库存', moq: '最小起订', timing: '专项交期', cost: '采购底价',
}

const catalogs = {
  硬件设备: {
    ...materials, tab: '设备目录', entity: '设备', code: '设备编码', name: '设备名称', spec: '型号规格',
  },
  代工生产: {
    tab: '产品与产能', entity: '产品', code: '产品编码', name: '产品名称', spec: '工艺与规格',
    stock: '参考产能/备货', moq: '最小起订量', timing: '交付周期', cost: '加工/采购底价',
  },
  物流仓储: {
    tab: '服务与路线', entity: '服务', code: '服务/路线编码', name: '路线名称', spec: '运力规格',
    stock: '可用运力/仓容', moq: '起运/起订量', timing: '参考时效', cost: '协议底价',
  },
  服务外包: {
    tab: '服务目录', entity: '服务', code: '服务编码', name: '服务名称', spec: '服务范围与标准',
    stock: '可排期余量', moq: '起购量/周期', timing: '完成时间指标', cost: '服务底价', textTiming: true,
  },
}

export const catalogLabels = type => Object.hasOwn(catalogs, type) ? catalogs[type] : materials
