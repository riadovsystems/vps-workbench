"""Everything the bot says, in two languages. To add a third one, copy a dictionary and translate it."""

from __future__ import annotations

EN = {
    "topic.logs": "Logs",
    "topic.backups": "Backups",
    "topic.claude": "Claude",
    "topic.leads": "Leads",
    "repeats": "{count} more like this in {minutes} min",
    "lead.title": "Lead",
    "lead.name": "Name",
    "lead.contact": "Contact",
    "lead.page": "Page",
    "monitor.down": "does not answer since {since}\n{error} · failures in a row: {failures}",
    "monitor.up": "answers again since {now} · was down for {duration}",
    "monitor.timeout": "no answer in {seconds} s",
    "monitor.name": "no such name in the network (is the container stopped?)",
    "monitor.refused": "connection refused",
    "minutes": "{minutes} min",
    "hours": "{hours} h {minutes} min",
    "setup.done": "Connected. Now start the stack on the server: python3 scripts/stack.py up",
    "start.title": "The service bot works",
    "start.topic": "topic is ready",
    "topics.off": (
        "Topics are off in this chat, so everything comes here together. To get separate topics: @BotFather → "
        "/mybots → this bot → Bot Settings → turn on topics (threads) in private chats. The bot will create them "
        "itself within 10 minutes, or at once after /start."
    ),
    "menu.command": "Menu of the topic",
    "menu.none": "This topic has no menu",
    "menu.sources": "Sources since the start of the bot",
    "menu.sources.none": "nothing has come yet",
    "menu.sources.row": "{total}, last at {time}",
    "menu.refresh": "Refresh",
    "emoji.ids": "Ids of the custom emoji, for bot/emojis.py:",
}

UK = {
    "topic.logs": "Logs",
    "topic.backups": "Backups",
    "topic.claude": "Claude",
    "topic.leads": "Заявки",
    "repeats": "ще {count} таких за {minutes} хв",
    "lead.title": "Заявка",
    "lead.name": "Ім'я",
    "lead.contact": "Контакт",
    "lead.page": "Сторінка",
    "monitor.down": "не відповідає з {since}\n{error} · збоїв поспіль: {failures}",
    "monitor.up": "знову відповідає з {now} · не відповідав {duration}",
    "monitor.timeout": "немає відповіді за {seconds} с",
    "monitor.name": "такого імені в мережі немає (контейнер зупинено?)",
    "monitor.refused": "з'єднання відхилено",
    "minutes": "{minutes} хв",
    "hours": "{hours} год {minutes} хв",
    "setup.done": "Підключено. Тепер запустіть стек на сервері: python3 scripts/stack.py up",
    "start.title": "Службовий бот працює",
    "start.topic": "гілка готова",
    "topics.off": (
        "Гілки в цьому чаті вимкнено, тож усе приходить сюди разом. Щоб мати окремі гілки: @BotFather → /mybots → "
        "цей бот → Bot Settings → увімкніть гілки (topics, threads) в особистих чатах. Бот створить їх сам за "
        "10 хвилин або одразу після /start."
    ),
    "menu.command": "Меню гілки",
    "menu.none": "У цієї гілки немає меню",
    "menu.sources": "Джерела від запуску бота",
    "menu.sources.none": "ще нічого не приходило",
    "menu.sources.row": "{total}, останнє о {time}",
    "menu.refresh": "Оновити",
    "emoji.ids": "Id преміум-емодзі для bot/emojis.py:",
}

LANGUAGES = {"en": EN, "uk": UK}
_current = EN


def use(language: str) -> None:
    global _current
    _current = LANGUAGES[language]


def t(key: str, **values: object) -> str:
    return _current[key].format(**values)
