import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'
import { resolve, dirname } from 'node:path'

const __dirname = dirname(fileURLToPath(import.meta.url))

export default defineConfig({
  // 相对路径，便于 Electron 用 file:// 加载打包后的 dist
  base: './',
  plugins: [vue()],
  resolve: {
    alias: {
      '@': '/src',
    },
  },
  build: {
    rollupOptions: {
      // 多入口：主应用 index.html + 桌宠 pet.html（透明置顶小窗口）+ 视觉识别独立窗口 vision.html（手语/表情）+ 听障实时字幕 captions.html + 选屏器 picker.html
      input: {
        main: resolve(__dirname, 'index.html'),
        pet: resolve(__dirname, 'pet.html'),
        vision: resolve(__dirname, 'vision.html'),
        captions: resolve(__dirname, 'captions.html'),
        picker: resolve(__dirname, 'picker.html'),
      },
    },
  },
  optimizeDeps: {
    // @sherpaw/kws 及其依赖自带 Worker + WASM / ESM，预构建会破坏内部路径，必须排除整条链
    exclude: ['@sherpaw/kws', '@sherpaw/preloader', '@sherpaw/shared', '@moeru/eventa'],
    // picomatch 是 CJS，@moeru/eventa 用 default 导入；强制预构建以生成正确的 default 互操作
    include: ['picomatch'],
  },
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/sse': 'http://127.0.0.1:8000',
    },
  },
})
