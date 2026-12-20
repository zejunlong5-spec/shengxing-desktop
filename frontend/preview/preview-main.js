// 浏览器预览入口：先装 Electron API mock，再加载与 Electron 相同的渲染入口。
// 该文件只在 /preview.html 中使用，不参与正式构建与业务逻辑。
import './mockElectron.js'
import '../src/main.js'
