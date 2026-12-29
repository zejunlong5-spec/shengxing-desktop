<!--
  VisionApp.vue — 视觉识别独立窗口（手语识别 / 表情识别）

  由主窗口「功能中心 → 手语识别 / 表情识别」通过 window.electron.openVisionWindow(tab)
  打开独立 BrowserWindow 加载 vision.html。窗口独立于主界面：
    - 摄像头识别时主窗口照常使用（不挡聊天/日程，也不用把主界面缩成小窗）
    - 关闭本窗口只销毁识别窗口，不影响声行主程序
    - 主窗口再次点菜单时复用同一窗口，并通过 IPC vision:switch-tab 切换页签
-->
<template>
  <div class="va-root">
    <header class="va-bar">
      <div class="va-title">
        <!-- 图标别再和「手语识别」页签的 🤟 撞了：总标题用眼睛，三个页签各用各的 -->
        <span class="va-title-icon" aria-hidden="true">👁️</span>
        <span>视觉识别</span>
        <small>手语 / 表情 / 识物 · 独立窗口</small>
      </div>
      <div class="va-tabs" role="tablist" aria-label="视觉识别功能">
        <button
          type="button"
          role="tab"
          class="va-tab"
          :class="{ active: tab === 'sign' }"
          :aria-selected="tab === 'sign'"
          @click="setTab('sign')"
        >🤟 手语识别</button>
        <button
          type="button"
          role="tab"
          class="va-tab"
          :class="{ active: tab === 'face' }"
          :aria-selected="tab === 'face'"
          @click="setTab('face')"
        >😊 表情识别</button>
        <button
          type="button"
          role="tab"
          class="va-tab"
          :class="{ active: tab === 'qr' }"
          :aria-selected="tab === 'qr'"
          @click="setTab('qr')"
        >🔍 识物</button>
      </div>
      <div class="va-right">
        <span class="va-hint">可和声行主界面同时使用，关掉本窗口不影响主程序</span>
        <el-button size="small" @click="closeWin">关闭窗口</el-button>
      </div>
    </header>

    <main class="va-body">
      <div v-if="tab === 'sign'" class="va-pane va-sign">
        <SignPanel @close="closeWin" />
      </div>
      <div v-else-if="tab === 'face'" class="va-pane va-face">
        <FacePanel @close="closeWin" />
      </div>
      <div v-else class="va-pane va-qr">
        <QrPanel @close="closeWin" />
      </div>
    </main>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import SignPanel from '@/components/SignPanel.vue'
import FacePanel from '@/components/FacePanel.vue'
import QrPanel from '@/components/QrPanel.vue'
import { normalizeVisionTab } from '@/utils/visionWindow'

function readInitialTab() {
  try {
    const q = new URLSearchParams(window.location.search).get('tab')
    if (q === 'face' || q === 'sign' || q === 'qr') return q
  } catch { /* ignore */ }
  return 'sign'
}

const tab = ref(readInitialTab())

function setTab(t) {
  tab.value = normalizeVisionTab(t)
}

function closeWin() {
  try {
    if (window.electron?.closeVisionWindow) {
      window.electron.closeVisionWindow()
      return
    }
  } catch { /* ignore */ }
  try { window.close() } catch { /* ignore */ }
}

let offVisionTab = null
onMounted(() => {
  // 主窗口再次点「手语识别 / 表情识别」时复用本窗口并切页签
  if (window.electron?.onVisionTab) {
    offVisionTab = window.electron.onVisionTab((t) => setTab(t))
  }
})
onBeforeUnmount(() => {
  try { offVisionTab?.() } catch { /* ignore */ }
})
</script>

<style>
html, body, #app {
  height: 100%;
  margin: 0;
}
body {
  background: #f5f7fa;
  font-family: system-ui, "Microsoft YaHei", sans-serif;
  overflow: hidden;
}
</style>

<style scoped>
.va-root {
  height: 100vh;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
}
.va-bar {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 8px 14px;
  background: #ffffff;
  border-bottom: 1px solid #e4e7ed;
  flex-shrink: 0;
}
.va-title {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 15px;
  font-weight: 600;
  color: #2d3748;
  white-space: nowrap;
}
.va-title-icon { font-size: 18px; }
.va-title small {
  font-weight: 400;
  font-size: 12px;
  color: #909399;
}
.va-tabs {
  display: flex;
  gap: 6px;
}
.va-tab {
  border: 1px solid #dcdfe6;
  background: #fff;
  color: #606266;
  font-size: 14px;
  padding: 6px 14px;
  border-radius: 16px;
  cursor: pointer;
  transition: all .15s;
}
.va-tab:hover { color: #409eff; border-color: #c6e2ff; background: #ecf5ff; }
.va-tab.active {
  color: #fff;
  background: #409eff;
  border-color: #409eff;
  font-weight: 600;
}
.va-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.va-hint {
  font-size: 12px;
  color: #909399;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.va-body {
  flex: 1;
  min-height: 0;
  padding: 10px 12px 12px;
  box-sizing: border-box;
  display: flex;
}
.va-pane {
  flex: 1;
  min-width: 0;
  min-height: 0;
  height: 100%;
}
/* 表情识别面板原本按弹窗宽度设计（4:3 自适应高度），独立窗口里让它填满高度不给空白 */
.va-face {
  max-width: 640px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
}
.va-face :deep(.fp-panel) { height: 100%; }
.va-face :deep(.fp-video-wrap) {
  flex: 1;
  min-height: 0;
  aspect-ratio: auto;
}
/* 扫码页签：和表情面板一样限制最大宽度、纵向撑满，结果区紧贴视频下方 */
.va-qr {
  max-width: 640px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
}
</style>