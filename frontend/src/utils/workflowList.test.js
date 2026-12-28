import { describe, it, expect } from 'vitest'
import { normalizeWorkflowList } from './workflowList'

describe('normalizeWorkflowList', () => {
  it('数组原样返回', () => {
    expect(normalizeWorkflowList([{ id: 1 }])).toEqual([{ id: 1 }])
  })
  it('对象包裹形态取内层数组', () => {
    expect(normalizeWorkflowList({ workflows: [{ id: 2 }] })).toEqual([{ id: 2 }])
    expect(normalizeWorkflowList({ items: [] })).toEqual([])
    expect(normalizeWorkflowList({ list: [{ id: 3 }] })).toEqual([{ id: 3 }])
  })
  it('空/异常形态返回空数组不抛错', () => {
    expect(normalizeWorkflowList(null)).toEqual([])
    expect(normalizeWorkflowList(undefined)).toEqual([])
    expect(normalizeWorkflowList({})).toEqual([])
    expect(normalizeWorkflowList({ workflows: 'nope' })).toEqual([])
    expect(normalizeWorkflowList('nope')).toEqual([])
  })
})
