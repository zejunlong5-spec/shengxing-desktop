// @vitest-environment happy-dom
import { describe, expect, it } from 'vitest'
import {
  unwrapEnvelope,
  memoryScore,
  memoryVectorCount,
  memoryProviderLabel,
} from './apiEnvelope'

describe('unwrapEnvelope', () => {
  it('取包装里的 data', () => {
    expect(unwrapEnvelope({ status: 'ok', message: '', data: { total: 12 } })).toEqual({ total: 12 })
  })

  it('没有包装时原样返回（老接口/第三方）', () => {
    expect(unwrapEnvelope({ items: [1, 2] })).toEqual({ items: [1, 2] })
    expect(unwrapEnvelope([1, 2])).toEqual([1, 2])
  })

  it('data 为 null 时不误当包装', () => {
    expect(unwrapEnvelope({ data: null, items: [] })).toEqual({ data: null, items: [] })
    expect(unwrapEnvelope(null)).toBe(null)
  })
})

describe('memoryScore', () => {
  it('优先用余弦相似度', () => {
    expect(memoryScore({ similarity: 0.45, score: 0.72 })).toBe(0.45)
  })

  it('退回旧 score 字段', () => {
    expect(memoryScore({ score: 0.72 })).toBe(0.72)
  })

  it('两个都没有时返回 null（不渲染分数条）', () => {
    expect(memoryScore({ key: 'seat' })).toBe(null)
    expect(memoryScore(null)).toBe(null)
  })
})

describe('memoryVectorCount / memoryProviderLabel', () => {
  it('优先本地语义向量条数', () => {
    expect(memoryVectorCount({ vector_count: 12, local_vector_count: 3 })).toBe(3)
    expect(memoryVectorCount({ vector_count: 12 })).toBe(12)
    expect(memoryVectorCount(null)).toBe(0)
  })

  it('给出向量来源的中文说法', () => {
    expect(memoryProviderLabel({ vec_provider: 'local-bge-small-zh' })).toBe('本地语义模型')
    expect(memoryProviderLabel({ vec_provider: 'cloud-zhipu-embedding-3' })).toBe('云端向量')
    expect(memoryProviderLabel({})).toBe('仅字面匹配')
    expect(memoryProviderLabel(null)).toBe('仅字面匹配')
  })
})
