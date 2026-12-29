// 注册安全电脑控制 IPC。生产 main.cjs 与自动化冒烟共用同一实现。
//
// 屏幕相关入口的分工（v40 起）：
//   - computer:action  screenshot / start_screen_record：先弹选屏器（全屏/某个屏幕/某个窗口）再执行
//   - screen:screenshot / screen:record-start：调用方（桌宠、主界面）已自己弹过选屏器，
//     直接把选中的 {sourceId} 或 {scope:'primary'} 传进来执行
//   - screen:capture（在 main.cjs 注册）：读屏/识屏取图，可带 {sourceId} 截指定窗口
const { ipcMain, screen, desktopCapturer } = require('electron')
const { executeAction } = require('./computerControl.cjs')
const { ScreenRecorder } = require('./screenRecorder.cjs')

function registerComputerControlIpc({
  app,
  diag = () => {},
  pickCaptureSource = null,
  captureWithSource = null,
  resolveSourceMeta = null,
} = {}) {
  const recorder = new ScreenRecorder({ app, diag })
  recorder.registerIpc(ipcMain)

  // 旧行为兜底：没传选屏器/取图函数时仍截主屏（自动化冒烟/单测只传 app）
  const capturePrimaryPng = async () => {
    const primary = screen.getPrimaryDisplay()
    const { width, height } = primary.workAreaSize || primary.size
    const sources = await desktopCapturer.getSources({
      types: ['screen'],
      thumbnailSize: { width, height },
    })
    if (!sources.length) return { ok: false, error: '没有找到可截取的屏幕。' }
    return { ok: true, image: sources[0].thumbnail.toPNG().toString('base64') }
  }

  const captureFor = async (sourceId) => {
    if (sourceId && typeof captureWithSource === 'function') {
      return await captureWithSource({ sourceId: String(sourceId) }, 'png')
    }
    return await capturePrimaryPng()
  }

  const startRecordFor = async (sourceId) => {
    if (!sourceId) return await recorder.start()
    if (typeof resolveSourceMeta !== 'function') return { ok: false, error: '录屏来源不可用。' }
    const meta = await resolveSourceMeta({ sourceId: String(sourceId) })
    return await recorder.start({ source: meta })
  }

  ipcMain.handle('computer:action', async (_event, payload) => {
    try {
      const action = payload && typeof payload === 'object' ? payload.action : ''
      // 模型触发的截图/录屏也先让用户选全屏还是某个窗口，看清要操作的范围
      if (action === 'screenshot' && typeof pickCaptureSource === 'function') {
        const picked = await pickCaptureSource('截图')
        if (!picked || !picked.ok) return { ok: false, cancelled: true, error: '已取消截图。' }
        return await executeAction(payload, {
          app,
          captureScreenshot: () => captureFor(picked.source && picked.source.id),
        })
      }
      if (action === 'start_screen_record' && typeof pickCaptureSource === 'function') {
        const picked = await pickCaptureSource('录屏')
        if (!picked || !picked.ok) return { ok: false, cancelled: true, error: '已取消录屏。' }
        try {
          return await startRecordFor(picked.source && picked.source.id)
        } catch (e) {
          diag('screen:record-start err: ' + (e && e.message || e))
          return { ok: false, error: String(e && e.message || e) }
        }
      }
      return await executeAction(payload, {
        app,
        startScreenRecord: () => recorder.start(),
        stopScreenRecord: () => recorder.stop(),
        captureScreenshot: capturePrimaryPng,
      })
    } catch (e) {
      diag('computer:action err: ' + (e && e.stack ? e.stack : e))
      return { ok: false, error: '电脑控制执行失败，请稍后再试。' }
    }
  })

  // 桌宠 / 主界面已弹过选屏器：按选中来源截 PNG 并保存到“屏幕截图”文件夹
  ipcMain.handle('screen:screenshot', async (_event, options = {}) => {
    try {
      const picked = options && typeof options === 'object' ? options : {}
      const sourceId = picked.sourceId ? String(picked.sourceId) : ''
      return await executeAction({ action: 'screenshot' }, {
        app,
        captureScreenshot: () => captureFor(sourceId),
      })
    } catch (e) {
      diag('screen:screenshot err: ' + (e && e.message || e))
      return { ok: false, error: String(e && e.message || e) }
    }
  })

  // 桌宠 / 主界面已弹过选屏器：按选中来源开始录屏（不传 sourceId 即主屏）
  ipcMain.handle('screen:record-start', async (_event, options = {}) => {
    try {
      const picked = options && typeof options === 'object' ? options : {}
      const sourceId = picked.sourceId ? String(picked.sourceId) : ''
      return await startRecordFor(sourceId)
    } catch (e) {
      diag('screen:record-start err: ' + (e && e.message || e))
      return { ok: false, error: String(e && e.message || e) }
    }
  })
}

module.exports = { registerComputerControlIpc }