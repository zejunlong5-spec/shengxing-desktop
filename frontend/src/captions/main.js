// 听障实时字幕独立窗口入口（captions.html）。
// 单独一个高对比大字窗口：抓电脑声音或麦克风，实时显示字幕，不影响主窗口继续使用声行。
import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import 'element-plus/dist/index.css'
import CaptionsApp from './CaptionsApp.vue'

const app = createApp(CaptionsApp)
app.use(ElementPlus, { locale: zhCn })
app.mount('#app')