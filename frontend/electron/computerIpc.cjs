// 注册安全电脑控制 IPC。生产 main.cjs 与自动化冒烟共用同一实现。
const { ipcMain, screen, desktopCapturer } = require('electron')
const { executeAction } = require('./computerControl.cjs')
const { ScreenRecorder } = require('./screenRecorder.cjs')

function registerComputerControlIpc({ app, diag = () => {} }) {
  const recorder = new ScreenRecorder({ app, diag })
  recorder.registerIpc(ipcMain)
  ipcMain.handle('computer:action', async (_event, payload) => {
    try {
      return await executeAction(payload, {
        app,
        startScreenRecord: () => recorder.start(),
        stopScreenRecord: () => recorder.stop(),
        captureScreenshot: async () => {
          const primary = screen.getPrimaryDisplay()
          const { width, height } = primary.workAreaSize || primary.size
          const sources = await desktopCapturer.getSources({
            types: ['screen'],
            thumbnailSize: { width, height },
          })
          if (!sources.length) return { ok: false, error: '没有找到可截取的屏幕。' }
          return { ok: true, image: sources[0].thumbnail.toPNG().toString('base64') }
        },
      })
    } catch (e) {
      diag('computer:action err: ' + (e && e.stack ? e.stack : e))
      return { ok: false, error: '电脑控制执行失败，请稍后再试。' }
    }
  })
}

module.exports = { registerComputerControlIpc }
