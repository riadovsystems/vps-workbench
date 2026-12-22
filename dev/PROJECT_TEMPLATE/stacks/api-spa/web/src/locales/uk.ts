// Базова мова коду (перша мова профілю). Ключі тут — еталонний список: кожен інший
// словник (locales/en.ts) типізований `Record<keyof typeof uk, string>`, тому забутий
// чи зайвий ключ валить `vue-tsc --build` (`npm run type-check`/`build`) — перевірку
// повноти дає сам TypeScript, окремого скрипта нема (README оверлею).
export default {
  // Назва мови ЇЇ ВЛАСНОЮ мовою — для перемикача (stores/ui.ts), а не хардкод у шаблоні.
  languageName: 'Українська',
  title: 'Кістяк API + SPA',
  subtitle: 'Мінімальна сторінка оверлею FastAPI + Vite + Vue 3 + TypeScript.',
  askServer: 'Запитати сервер',
  toggleTheme: 'Перемкнути тему',
  serverReplied: 'Сервер відповів',
}
