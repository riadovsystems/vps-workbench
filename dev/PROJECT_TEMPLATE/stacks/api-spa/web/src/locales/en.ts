import type uk from './uk'

// Той самий набір ключів, що й uk.ts (типізовано — Record<keyof typeof uk, string>
// провалить збірку, якщо ключ загубиться чи додасться лише тут).
const en: Record<keyof typeof uk, string> = {
  languageName: 'English',
  title: 'API + SPA skeleton',
  subtitle: 'Minimal page of the FastAPI + Vite + Vue 3 + TypeScript overlay.',
  askServer: 'Ask the server',
  toggleTheme: 'Toggle theme',
  serverReplied: 'Server replied',
}

export default en
