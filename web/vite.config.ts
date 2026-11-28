import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// base: './' → 相对资源路径，便于由 FastAPI 后端在任意子路径（/site/）下同源托管。
// https://vite.dev/config/
export default defineConfig({
  base: './',
  plugins: [react()],
})
