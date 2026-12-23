import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [vue()],
    server: {
      port: Number(env.VITE_PORT || 5174),
      strictPort: true,
      proxy: { '/api': { target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8001', changeOrigin: true } },
    },
    preview: { port: Number(env.VITE_PORT || 5174), strictPort: true },
    build: {
      rollupOptions: { output: { manualChunks: id => id.includes('node_modules/echarts') || id.includes('node_modules/zrender') ? 'charts' : id.includes('node_modules') ? 'vendor' : undefined } },
    },
  }
})
