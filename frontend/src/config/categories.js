// 事件分类：内部存储值 → 展示给用户的中文标签。
// 事件未指定分类时数据库存的是 'default'（见 calendar_backend/db.py），
// 不能直接把这个内部值展示给用户，统一在这里翻译。
// 新增分类时，在此表登记；未登记的值原样透传。
export const CAT_LABELS = {
  default: '未分类',
  work: '工作',
  life: '生活',
  study: '学习',
  travel: '出行',
  personal: '个人',
  other: '其他',
}

export function catLabel(cat) {
  if (cat === null || cat === undefined || cat === '') return '未分类'
  return CAT_LABELS[cat] || cat
}
