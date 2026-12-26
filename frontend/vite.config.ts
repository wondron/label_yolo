import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  // changeOrigin 要是 false：后端拿 Host 和 Origin 比，看请求是不是自己的页面发来的
  const proxy = { '/api': { target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8350', changeOrigin: false } }
  return {
    plugins: [react()],
    // 开发用，只监听本机。给别人用的是打包好、由后端提供的那一份
    server: { host: 'localhost', port: 5185, strictPort: true, proxy },
    preview: { host: 'localhost', port: 5185, strictPort: true, proxy },
  }
})
