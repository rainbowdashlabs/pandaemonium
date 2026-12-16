import {emberbox} from '@emberbox/ui/vite'
import vue from '@vitejs/plugin-vue'
import {defineConfig} from 'vite'

const backend = process.env.VITE_API_PROXY_TARGET || 'http://localhost:8000'

export default defineConfig({
    plugins: [vue(), emberbox()],
    server: {
        proxy: {
            '/api': {target: backend, changeOrigin: true, ws: true},
        },
    },
})
