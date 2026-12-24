# dev

Everything for developing the stack and your projects. The running server does not need it.

| Directory | What is in it |
|-----------|---------------|
| `dev/PROJECT_TEMPLATE/` | the template of a new project and the shared rules |
| `dev/docs/` | the queue, plans, log and decisions of the stack itself; the map is `dev/docs/README.md` (in Ukrainian) |
| `dev/tools/` | development tools: one file, or one directory, per tool |
| `dev/maintenance/` | rules and reports of the auditors: `docs/auditors.md` |

- **Do not put here:** scripts that the server needs (they go to `scripts/`), documents of one project (they live in its own
  `dev/docs/`).
- **Example:** a script that reads statistics: `dev/tools/my_report/`.

---

# dev (українською)

Усе для розробки стека й ваших проєктів. Серверу для роботи це не потрібно.

| Тека | Що в ній |
|------|----------|
| `dev/PROJECT_TEMPLATE/` | шаблон нового проєкту й спільні правила |
| `dev/docs/` | черга, плани, журнал і рішення самого стека; карта — `dev/docs/README.md` |
| `dev/tools/` | інструменти розробки: файл або тека на кожен |
| `dev/maintenance/` | правила й звіти аудиторів: `docs/auditors.uk.md` |

- **Чого не класти:** скрипти, потрібні серверу (вони в `scripts/`), документи одного проєкту (вони в його `dev/docs/`).
- **Приклад:** скрипт, що читає статистику: `dev/tools/my_report/`.
