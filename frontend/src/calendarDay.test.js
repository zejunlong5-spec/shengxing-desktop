// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h } from 'vue'
import { mount } from '@vue/test-utils'
import { useCalendarStore } from '@/stores/calendar'
import { useCalendarDay } from '@/composables/useCalendarDay'

vi.mock('@/db', () => ({ calendarDB: {} }))
vi.mock('@/db/sync', () => ({
  syncFromBackend: vi.fn(),
  restoreRemoteEvents: vi.fn(),
}))
vi.mock('@/composables/useBackend', () => ({
  useBackend: () => ({ isOnline: { value: false } }),
}))
vi.mock('@/api', () => ({}))

describe('calendar day rollover', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('moves a following selection from the old today to the new today', () => {
    const store = useCalendarStore()
    store.today = '2026-12-13'
    store.selectedDate = '2026-12-13'
    store.fetchDayEvents = vi.fn()
    store.fetchMonthEvents = vi.fn()
    store.fetchEnrichment = vi.fn()

    expect(store.refreshCalendarDay('2026-12-14')).toBe(true)
    expect(store.today).toBe('2026-12-14')
    expect(store.selectedDate).toBe('2026-12-14')
    expect(store.fetchDayEvents).toHaveBeenCalledWith('2026-12-14')
    expect(store.fetchMonthEvents).not.toHaveBeenCalled()
  })

  it('keeps a manually selected future date while updating today', () => {
    const store = useCalendarStore()
    store.today = '2026-12-13'
    store.selectedDate = '2026-12-20'
    store.fetchDayEvents = vi.fn()

    store.refreshCalendarDay('2026-12-14')
    expect(store.selectedDate).toBe('2026-12-20')
    expect(store.fetchDayEvents).not.toHaveBeenCalled()
  })

  it('follows the month/year across midnight and refreshes month markers', () => {
    const store = useCalendarStore()
    store.today = '2026-12-31'
    store.selectedDate = '2026-12-31'
    store.viewYear = 2026
    store.viewMonth = 12
    store.fetchDayEvents = vi.fn()
    store.fetchMonthEvents = vi.fn()
    store.fetchEnrichment = vi.fn()

    store.refreshCalendarDay('2027-01-01')
    expect(store.viewYear).toBe(2027)
    expect(store.viewMonth).toBe(1)
    expect(store.fetchMonthEvents).toHaveBeenCalledOnce()
    expect(store.fetchEnrichment).toHaveBeenCalledOnce()
  })

  it('does nothing when the date has not changed', () => {
    const store = useCalendarStore()
    store.fetchDayEvents = vi.fn()
    expect(store.refreshCalendarDay(store.today)).toBe(false)
    expect(store.fetchDayEvents).not.toHaveBeenCalled()
  })

  it('checks immediately and again when the window becomes visible', async () => {
    const check = vi.fn()
    const Comp = defineComponent({
      setup() { useCalendarDay(check); return () => h('div') },
    })
    const wrapper = mount(Comp)
    await vi.waitFor(() => expect(check).toHaveBeenCalledOnce())

    Object.defineProperty(document, 'visibilityState', {
      configurable: true, value: 'visible',
    })
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.waitFor(() => expect(check).toHaveBeenCalledTimes(2))
    wrapper.unmount()
  })
})
