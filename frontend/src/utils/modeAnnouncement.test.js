import { describe, expect, it } from 'vitest'
import { skipNextContextForMode, consumeContextSkipForMode } from './modeAnnouncement'

describe('mode announcement coalescing', () => {
  it('skips only the context announcement following a spoken mode confirmation', () => {
    skipNextContextForMode('care')
    expect(consumeContextSkipForMode('care')).toBe(true)
    expect(consumeContextSkipForMode('care')).toBe(false)
  })

  it('does not let a stale standard skip hide a later care announcement', () => {
    skipNextContextForMode('standard')
    expect(consumeContextSkipForMode('care')).toBe(false)
    expect(consumeContextSkipForMode('care')).toBe(false)
  })
})
