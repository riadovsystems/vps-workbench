# backups

Backups of the server: the scripts that make them, and the copies themselves.

- **Put here:** settings of the backups: `.env` and `data-mirrors.txt`.
- **Do not put here:** the only copy of anything. Keep a second one on another machine or in the cloud. The secret key must not be on the
  server at all.
- **Example:** `python3 scripts/stack.py backup` makes a copy, `python3 scripts/stack.py restore postgres my_shop --as check` opens it.

| Here | What it is |
|------|------------|
| `backup.py`, `Dockerfile`, `redis-restore.sh` | make the copies and put them back, in a container |
| `.env.example`, `data-mirrors.txt` | settings; list of large directories |
| `db/`, `files/`, `mirror/` | the encrypted copies: databases, the archive of files, large directories |
| `state/` | what the script remembers between the runs |
| `temp/` | restored files, and a copy made by hand before a risky change |

Git ignores the copies, `state/`, `.env` and `rclone.conf`.

How to turn it on and how to restore: [Backup and restore](../docs/backup.md).

---

# backups (українською)

Резервні копії сервера: скрипти, які їх роблять, і самі копії.

- **Що сюди класти:** налаштування бекапу — `.env` і `data-mirrors.txt`.
- **Чого не класти:** єдину копію чого-небудь. Другу тримайте на іншій машині або в хмарі. Секретного ключа на сервері не має бути взагалі.
- **Приклад:** `python3 scripts/stack.py backup` робить копію, `python3 scripts/stack.py restore postgres my_shop --as check` її відкриває.

| Тут | Що це |
|-----|-------|
| `backup.py`, `Dockerfile`, `redis-restore.sh` | роблять копії й повертають їх, у контейнері |
| `.env.example`, `data-mirrors.txt` | налаштування; список великих тек |
| `db/`, `files/`, `mirror/` | зашифровані копії: бази, архів файлів, великі теки |
| `state/` | те, що скрипт пам'ятає між запусками |
| `temp/` | відновлені файли й копія, зроблена руками перед ризикованою зміною |

Git ігнорує копії, `state/`, `.env` і `rclone.conf`.

Як увімкнути й як відновити — [Бекап і відновлення](../docs/backup.uk.md).
