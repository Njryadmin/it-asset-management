import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import App from './App.vue'
import router from './router'
import { permission } from './directives/permission'
import './styles/global.css'

const app = createApp(App)

// Global error handler - prevents blank pages on unhandled errors
app.config.errorHandler = (err, instance, info) => {
  console.error('Global error:', err, info)
  ElMessage.error('页面加载出错，请刷新重试')
}

// Handle unhandled promise rejections
window.addEventListener('unhandledrejection', (event) => {
  // Ignore browser extension / aborted request errors
  if (event.reason?.message?.includes('message channel') ||
      event.reason?.name === 'AbortError') {
    event.preventDefault()
    return
  }
  console.error('Unhandled rejection:', event.reason)
})

// Register Element Plus icons
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

app.use(createPinia())
app.use(router)
// 中文语言包：统一表格空态（暂无数据）、分页（共 N 条 / 20条/页）等组件内置文案
app.use(ElementPlus, { locale: zhCn })

// v-permission directive: gates buttons/actions on permission codes from /auth/me
app.directive('permission', permission)

app.mount('#app')
