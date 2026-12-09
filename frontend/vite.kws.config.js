import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

// 临时配置：仅构建 kws-test.html 验证页，验证 @sherpaw/kws 的生产打包（Rollup 能否正确处理）
export default defineConfig({
  base: './',
  plugins: [vue()],
  optimizeDeps: {
    exclude: ['@sherpaw/kws', '@sherpaw/preloader', '@sherpaw/shared', '@moeru/eventa'],
    include: ['picomatch'],
  },
  build: {
    outDir: 'dist-kws-test',
    emptyOutDir: true,
    rollupOptions: {
      input: {
        kwstest: fileURLToPath(new URL('./kws-test.html', import.meta.url)),
      },
    },
  },
})
