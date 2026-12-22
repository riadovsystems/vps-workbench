import { defineStore } from 'pinia'
import en from '@/locales/en'
import uk from '@/locales/uk'

export type Language = 'uk' | 'en'
export type Theme = 'light' | 'dark'

const DICTS: Record<Language, typeof uk> = { uk, en }

// Список для перемикача мови (HomeView.vue) — назви беруться з locales/*.ts
// (`languageName`), а не хардкодяться в шаблоні: додав мову в DICTS — вона сама
// з'явилась у переліку.
export const AVAILABLE_LANGUAGES: { code: Language; name: string }[] = (
  Object.keys(DICTS) as Language[]
).map((code) => ({ code, name: DICTS[code].languageName }))

function readStored(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null // приватне вікно / заблоковане сховище — не падати
  }
}

function writeStored(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* нема куди зберегти — це лише зручність, не джерело істини */
  }
}

export const useUiStore = defineStore('ui', {
  state: () => ({
    language: (readStored('language') as Language | null) ?? ('uk' as Language),
    theme: (readStored('theme') as Theme | null) ?? null,
  }),
  getters: {
    t: (state) => DICTS[state.language],
  },
  actions: {
    setLanguage(language: Language) {
      this.language = language
      writeStored('language', language)
    },
    toggleTheme() {
      const next: Theme = this.theme === 'dark' ? 'light' : 'dark'
      this.theme = next
      writeStored('theme', next)
      document.documentElement.setAttribute('data-theme', next)
    },
  },
})
