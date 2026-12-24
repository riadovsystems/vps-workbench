# backups

Backups of the server: the scripts that make them, and the copies themselves.

- **Put here:** backup and restore scripts and their settings.
- **Do not put here:** the only copy of anything. Keep a second one on another machine or in the cloud.
- **Example:** `backups/backup.sh`; the copies go to `db/` (database dumps), `files/`, `logs/` and `temp/` (a copy made by hand
  before a risky change).

Git ignores `db/`, `files/`, `logs/` and `temp/`: dumps contain personal data and passwords.

The directory has no scripts yet.

---

# backups (українською)

Резервні копії сервера: скрипти, які їх роблять, і самі копії.

- **Що сюди класти:** скрипти бекапу й відновлення та їхні налаштування.
- **Чого не класти:** єдину копію чого-небудь. Другу тримайте на іншій машині або в хмарі.
- **Приклад:** `backups/backup.sh`; копії йдуть у `db/` (дампи баз), `files/`, `logs/` і `temp/` (копія, зроблена руками перед
  ризикованою зміною).

Git ігнорує `db/`, `files/`, `logs/` і `temp/`: у дампах є персональні дані й паролі.

Скриптів у теці ще немає.
