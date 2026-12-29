// 视觉识别独立窗口入口：手语识别 / 表情识别。
// 单独一个窗口（vision.html），打开后不影响主窗口继续使用声行。
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import 'element-plus/dist/index.css'
import VisionApp from './VisionApp.vue'

const app = createApp(VisionApp)
app.use(createPinia())
app.use(ElementPlus, { locale: zhCn })
app.mount('#app')