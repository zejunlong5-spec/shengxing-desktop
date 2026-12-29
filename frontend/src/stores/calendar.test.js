import { describe, it, expect, beforeEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ref } from 'vue'

// ---- 内存版 IndexedDB ----
const dbMap = new Map()
vi.mock('@/db', () => ({
  calendarDB: {
    async putEvent(ev) { dbMap.set(ev.id, { ...ev }) },
    async getEventById(id) { return dbMap.get(id) || null },
    async removeEvent(id) { dbMap.delete(id) },
    async getAllEvents() { return [...dbMap.values()] },
    async getEventsByDate(d) { return [...dbMap.values()].filter(e => e.event_date === d) },
    async getEventsByMonth() { return [...dbMap.values()] },
    async count() { return dbMap.size },
    async searchEvents() { return [] },
  },
}))
vi.mock('@/db/sync', () => ({
  syncFromBackend: vi.fn(async () => ({ success: true, mode: 'local-only', count: dbMap.size })),
  restoreRemoteEvents: vi.fn(async () => 0),
}))

// ---- 可控后端在线状态 ----
const backendState = { online: ref(false), checked: ref(true), retrying: ref(false) }
const probeMock = vi.fn(async () => backendState.online.value)
vi.mock('@/composables/useBackend', () => ({
  useBackend: () => ({
    ...backendState,
    probe: probeMock,
    probed: () => true,
    onOnline: () => () => {},
  }),
}))

// ---- API mock ----
const apiCreate = vi.fn(async () => ({ data: { id: 42 } }))
const apiUpdate = vi.fn(async () => ({ data: { id: 42 } }))
const apiDelete = vi.fn(async () => ({ data: null }))
const apiGetAll = vi.fn(async () => ({ data: [] }))
vi.mock('@/api', () => ({
  createEvent: (...a) => apiCreate(...a),
  updateEvent: (...a) => apiUpdate(...a),
  deleteEvent: (...a) => apiDelete(...a),
  getAllEvents: (...a) => apiGetAll(...a),
  getCalendarEnrichment: vi.fn(async () => ({ data: {} })),
  analyzeAgenda: vi.fn(async () => ({ data: {} })),
  queryTrains: vi.fn(async () => ({ data: { days: [] } })),
  getCountries: vi.fn(async () => ({ data: [] })),
  getTrainCities: vi.fn(async () => ({ data: [] })),
  getStationsByCity: vi.fn(async () => ({ data: [] })),
  getAirportCities: vi.fn(async () => ({ data: [] })),
  getAirportsByCity: vi.fn(async () => ({ data: [] })),
  searchFlightsApi: vi.fn(async () => ({ data: { flights: [] } })),
  queryFlightStatusApi: vi.fn(async () => ({ data: {} })),
}))

import { useCalendarStore, migrateLegacyCitySelection } from './calendar'

function mockStorage() {
  const data = {}
  globalThis.localStorage = {
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => { data[k] = String(v) },
    removeItem: (k) => { delete data[k] },
  }
  return data
}

const flushMicro = () => new Promise(r => setTimeout(r, 0))

describe('calendar 离线队列回放', () => {
  let storage
  beforeEach(() => {
    dbMap.clear()
    storage = mockStorage()
    backendState.online.value = false
    apiCreate.mockClear(); apiUpdate.mockClear(); apiDelete.mockClear(); apiGetAll.mockClear()
    apiCreate.mockResolvedValue({ data: { id: 42 } })
    apiGetAll.mockResolvedValue({ data: [] })
    setActivePinia(createPinia())
  })

  it('离线新建：本地可见、入队并持久化；上线回放后补 backend_id 并清队', async () => {
    const store = useCalendarStore()
    const { data: ev } = await store.createEvent({ title: '离线日程', event_date: '2026-12-31', event_time: '09:00' })
    await flushMicro()
    expect(dbMap.get(ev.id)?.title).toBe('离线日程')
    expect(store.pendingSync).toHaveLength(1)
    expect(JSON.parse(storage['shengxing.pendingSync.v1'])).toHaveLength(1)
    expect(apiCreate).not.toHaveBeenCalled()

    backendState.online.value = true
    const done = await store.flushPendingSync()
    expect(done).toBe(1)
    expect(apiCreate).toHaveBeenCalledTimes(1)
    expect(dbMap.get(ev.id)?.backend_id).toBe(42)
    expect(store.pendingSync).toHaveLength(0)
    expect(JSON.parse(storage['shengxing.pendingSync.v1'])).toHaveLength(0)
  })

  it('离线新建后又删除：撤销排队操作，不通知后端', async () => {
    const store = useCalendarStore()
    const { data: ev } = await store.createEvent({ title: '删我', event_date: '2026-12-31', event_time: '10:00' })
    await flushMicro()
    await store.deleteEvent(ev.id)
    await flushMicro()
    expect(store.pendingSync).toHaveLength(0)
    backendState.online.value = true
    await store.flushPendingSync()
    expect(apiCreate).not.toHaveBeenCalled()
    expect(apiDelete).not.toHaveBeenCalled()
  })

  it('离线修改从未同步的日程：回放时按新建推送最新内容', async () => {
    const store = useCalendarStore()
    const { data: ev } = await store.createEvent({ title: '原题', event_date: '2026-12-31', event_time: '11:00' })
    await flushMicro()
    await store.updateEvent(ev.id, { title: '新题' })
    await flushMicro()
    backendState.online.value = true
    await store.flushPendingSync()
    expect(apiCreate).toHaveBeenCalled()
    const pushedTitles = apiCreate.mock.calls.map(c => c[0].title)
    expect(pushedTitles).toContain('新题')
    expect(store.pendingSync).toHaveLength(0)
  })

  it('回放失败保留队首，不风暴重试', async () => {
    const store = useCalendarStore()
    await store.createEvent({ title: '会失败', event_date: '2026-12-31', event_time: '12:00' })
    await flushMicro()
    backendState.online.value = true
    apiCreate.mockRejectedValueOnce(Object.assign(new Error('boom'), { response: { status: 500 } }))
    const done = await store.flushPendingSync()
    expect(done).toBe(0)
    expect(store.pendingSync).toHaveLength(1)
    expect(apiCreate).toHaveBeenCalledTimes(1)
  })

  it('updateEvent 不允许调用方覆盖本地 id / backend_id', async () => {
    const store = useCalendarStore()
    const { data: ev } = await store.createEvent({ title: '甲', event_date: '2026-12-31', event_time: '13:00' })
    await flushMicro()
    const res = await store.updateEvent(ev.id, { id: 'hacked', backend_id: 999, title: '乙' })
    expect(res.data.id).toBe(ev.id)
    expect(res.data.backend_id).toBeNull()
    expect(res.data.title).toBe('乙')
  })
})

describe('calendar 查票离线反馈与 getter', () => {
  beforeEach(() => {
    dbMap.clear()
    mockStorage()
    backendState.online.value = false
    setActivePinia(createPinia())
  })

  it('离线查车次：给出 query_failed 提示并清掉旧结果', async () => {
    const store = useCalendarStore()
    store.trainQueryResults = { days: [{ date: '2026-12-31', trains: [{ train_no: 'G1' }] }] }
    await store.runTrainQuery({ from_station: '武汉', to_station: '上海', start_date: '2026-12-31', end_date: '2026-12-31' })
    expect(store.trainQueryResults.query_status).toBe('query_failed')
    expect(store.trainQueryResults.hint).toContain('连不上本地服务')
    expect(store.trainQueryResults.days).toEqual([])
  })

  it('离线查航班/航班状态：有可见错误而非静默无反应', async () => {
    const store = useCalendarStore()
    await store.searchFlights('WUH', 'SHA', '2026-12-31')
    expect(store.flightQueried).toBe(true)
    expect(store.flightError).toContain('连不上本地服务')
    await store.queryFlightStatus('CA1234', '2026-12-31')
    expect(store.flightStatusQueried).toBe(true)
    expect(store.flightStatusError).toContain('连不上本地服务')
  })

  it('localEventCount getter 不抛错', () => {
    const store = useCalendarStore()
    store.monthEvents = [{ id: 1 }, { id: 2 }]
    expect(store.localEventCount).toBe(2)
  })
})

describe('「我的城市」= 默认出发地（车次 / 机票一起同步）', () => {
  beforeEach(() => {
    dbMap.clear()
    mockStorage()
    setActivePinia(createPinia())
  })

  it('setHomeCity 同时写 trainFromCity 与 airportFromCity，并落 localStorage', () => {
    const store = useCalendarStore()
    store.trainFromCity = '北京'
    store.airportFromCity = '北京'
    store.setHomeCity('武汉')
    expect(store.homeCity).toBe('武汉')
    expect(store.trainFromCity).toBe('武汉')
    expect(store.airportFromCity).toBe('武汉')
    expect(globalThis.localStorage.getItem('homeCity')).toBe('武汉')
    expect(globalThis.localStorage.getItem('trainFromCity')).toBe('武汉')
    expect(globalThis.localStorage.getItem('airportFromCity')).toBe('武汉')
  })

  it('空字符串回落北京（原有语义不变）', () => {
    const store = useCalendarStore()
    store.setHomeCity('   ')
    expect(store.homeCity).toBe('北京')
    expect(store.trainFromCity).toBe('北京')
  })

  it('setAirportFromCity 单独改机票出发城市，不影响我的城市', () => {
    const store = useCalendarStore()
    store.setHomeCity('武汉')
    store.setAirportFromCity('上海')
    expect(store.airportFromCity).toBe('上海')
    expect(store.homeCity).toBe('武汉')
    expect(globalThis.localStorage.getItem('airportFromCity')).toBe('上海')
  })
})

describe('旧版「我的城市」残留数据一次性迁移（修"改了还是北京"）', () => {
  it('有 homeCity 且无迁移标记：trainFromCity / airportFromCity 被 homeCity 覆盖，并打标记', () => {
    const data = mockStorage()
    data.homeCity = '武汉'
    data.trainFromCity = '北京'   // 旧版只写 homeCity 留下的历史值
    expect(migrateLegacyCitySelection()).toBe(true)
    expect(data.trainFromCity).toBe('武汉')
    expect(data.airportFromCity).toBe('武汉')
    expect(data.sxCityMigrated).toBe('1')
  })

  it('已打过标记（新版里手动选过出发城市）不再覆盖', () => {
    const data = mockStorage()
    data.homeCity = '武汉'; data.trainFromCity = '北京'; data.sxCityMigrated = '1'
    expect(migrateLegacyCitySelection()).toBe(false)
    expect(data.trainFromCity).toBe('北京')
    expect(data.airportFromCity).toBeUndefined()
  })

  it('没设置过我的城市（无 homeCity）：不覆盖已选的出发城市，只打标记', () => {
    const data = mockStorage()
    data.trainFromCity = '上海'
    expect(migrateLegacyCitySelection()).toBe(true)
    expect(data.trainFromCity).toBe('上海')
    expect(data.sxCityMigrated).toBe('1')
  })
})
