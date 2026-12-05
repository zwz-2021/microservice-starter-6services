import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  // Only non-secret service addresses belong here. Never load the repository's .env.
  const env = loadEnv(mode, process.cwd(), 'API_')
  const proxies = {
    '^/api/(auth|users|admin/users)([/?]|$)': env.API_USER_TARGET || 'http://127.0.0.1:8081',
    '^/api/(products|admin/products)([/?]|$)': env.API_PRODUCT_TARGET || 'http://127.0.0.1:8082',
    '^/api/(inventory|admin/inventory)([/?]|$)': env.API_INVENTORY_TARGET || 'http://127.0.0.1:8083',
    '^/api/cart([/?]|$)': env.API_CART_TARGET || 'http://127.0.0.1:8084',
    '^/api/orders([/?]|$)': env.API_ORDER_TARGET || 'http://127.0.0.1:8085',
  }
  const proxy = Object.fromEntries(Object.entries(proxies).map(([path, target]) => [path, { target, changeOrigin: true }]))
  return {
    plugins: [vue()],
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    server: { host: '127.0.0.1', port: 5173, strictPort: true, proxy },
    preview: { host: '127.0.0.1', port: 4173, strictPort: true, proxy },
    build: { sourcemap: false, rollupOptions: { output: { manualChunks: { 'vue-vendor': ['vue', 'vue-router', 'pinia'], 'element-plus': ['element-plus'] } } } },
  }
})
