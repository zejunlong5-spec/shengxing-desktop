'use strict'

// 手势监听页 preload：只暴露两个最小接口（事件上报 + 诊断日志），
// 页面本身无 Node 能力（contextIsolation: true）。
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('gestureWatch', {
  report: (evt) => { try { ipcRenderer.send('gesture-watch:event', evt) } catch (e) {} },
  diag: (msg) => { try { ipcRenderer.send('gesture-watch:diag', String(msg)) } catch (e) {} },
})
