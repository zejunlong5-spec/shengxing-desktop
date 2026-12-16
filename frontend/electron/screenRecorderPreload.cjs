'use strict'

const { contextBridge, ipcRenderer } = require('electron')

// 仅暴露录制生命周期消息；不暴露屏幕来源、文件路径或任意 IPC。
contextBridge.exposeInMainWorld('screenRecorderHost', {
  onStart: (callback) => ipcRenderer.on('recorder:start', () => callback()),
  onStop: (callback) => ipcRenderer.on('recorder:stop', () => callback()),
  started: (payload) => ipcRenderer.send('recorder:started', payload),
  error: (code) => ipcRenderer.send('recorder:error', { code }),
  chunk: (bytes) => ipcRenderer.invoke('recorder:chunk', bytes),
  finished: (payload) => ipcRenderer.send('recorder:finished', payload),
})
