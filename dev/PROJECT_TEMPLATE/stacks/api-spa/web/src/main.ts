import './styles/tokens.css'

import { createPinia } from 'pinia'
import { createApp } from 'vue'

import App from './App.vue'
import { router } from './router'

// Тема — ДО монтування застосунку, інакше перший кадр блимає світлою темою.
try {
  const saved = localStorage.getItem('theme')
  if (saved === 'dark' || saved === 'light') {
    document.documentElement.setAttribute('data-theme', saved)
  }
} catch {
  /* localStorage недоступний — лишається системна тема */
}

const app = createApp(App)

app.use(createPinia())
app.use(router)

app.mount('#app')
