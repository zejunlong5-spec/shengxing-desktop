// @vitest-environment happy-dom
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => {
  const http = {
    interceptors: { response: { use: vi.fn() } },
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  }
  return {
    http,
    error: vi.fn(),
    successHandler: null,
    errorHandler: null,
  }
})

vi.mock('axios', () => ({
  default: { create: vi.fn(() => mocks.http) },
}))

vi.mock('element-plus', () => ({
  ElMessage: { error: mocks.error },
}))

await import('./index')

function responseError(config = {}, response = undefined) {
  return { config, response }
}

describe('HTTP startup error feedback', () => {
  beforeAll(() => {
    const [ok, fail] = mocks.http.interceptors.response.use.mock.calls[0]
    mocks.successHandler = ok
    mocks.errorHandler = fail
  })

  beforeEach(() => {
    vi.clearAllMocks()
    vi.useFakeTimers()
    // 越过启动期静默窗口（APP_STARTED_AT + 10s），否则 generic network failure 会被静默吞掉
    vi.setSystemTime(new Date(Date.now() + 60_000))
  })

  it('dedupes simultaneous generic network failures', async () => {
    await expect(mocks.errorHandler(responseError())).rejects.toBeTruthy()
    await expect(mocks.errorHandler(responseError())).rejects.toBeTruthy()
    expect(mocks.error).toHaveBeenCalledTimes(1)
    expect(mocks.error).toHaveBeenCalledWith('网络异常，请稍后重试')

    vi.advanceTimersByTime(1600)
    await expect(mocks.errorHandler(responseError())).rejects.toBeTruthy()
    expect(mocks.error).toHaveBeenCalledTimes(2)
    vi.useRealTimers()
  })

  it('never shows global toasts for silent background requests', async () => {
    await expect(mocks.errorHandler(responseError({ silent: true }))).rejects.toBeTruthy()
    await expect(mocks.errorHandler(responseError({ silent: true }))).rejects.toBeTruthy()
    const businessError = {
      data: { status: 'error', message: '后台恢复失败' },
      config: { silent: true },
    }
    await expect(mocks.successHandler(businessError)).rejects.toBeTruthy()
    expect(mocks.error).not.toHaveBeenCalled()
    vi.useRealTimers()
  })

  it('keeps concrete server errors visible for explicit requests', async () => {
    const response = { status: 500, data: { message: '日程写入失败' } }
    await expect(mocks.errorHandler(responseError({}, response))).rejects.toBeTruthy()
    await expect(mocks.errorHandler(responseError({}, response))).rejects.toBeTruthy()
    expect(mocks.error).toHaveBeenCalledTimes(2)
    expect(mocks.error).toHaveBeenNthCalledWith(1, '日程写入失败')
    vi.useRealTimers()
  })
})
