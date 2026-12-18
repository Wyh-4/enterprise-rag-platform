import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { useAuthStore, wireHttpToAuth } from './stores/auth'
import { useRealtimeStore } from './stores/realtime'
import { useBrandingStore } from './stores/branding'
import './styles/main.css'

const app = createApp(App)
const pinia = createPinia()

app.use(pinia)
app.use(router)

// 接线：http 层 ↔ 认证 store；实时 store 初始化
wireHttpToAuth()
useRealtimeStore()

// 品牌（名称/logo/主色/favicon）先行加载，再恢复登录态
const branding = useBrandingStore()
const auth = useAuthStore()

void branding
  .boot()
  .catch(() => undefined)
  .finally(() => {
    void auth.boot().finally(() => {
      app.mount('#app')
    })
  })
