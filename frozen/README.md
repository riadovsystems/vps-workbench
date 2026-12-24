# frozen

Projects that no longer run but may be needed again.

- **Put here:** one directory per project: `FROZEN.md` (why it was stopped, what was running, how to bring it back), the encrypted
  archive with the code, `.env` and a database dump, and the checksum of the archive.
- **Do not put here:** running projects, archives without encryption, the key to an archive.
- **Example:** `frozen/old_shop/FROZEN.md`, `frozen/old_shop/old_shop_2026-01-31.tar.zst.age`, the same name with `.sha256`.

Git keeps `FROZEN.md` and the checksum. It ignores the archives (`*.age`, `*.tar*`) and the unpacked copy in
`frozen/<name>/code/`, so keep a second copy of an archive elsewhere. Try to unpack it before you delete the project.

---

# frozen (українською)

Проєкти, які вже не працюють, але можуть знадобитися.

- **Що сюди класти:** по теці на проєкт: `FROZEN.md` (чому зупинено, що працювало, як повернути), зашифрований архів із кодом,
  `.env` і дампом бази та контрольну суму архіву.
- **Чого не класти:** проєкти, що працюють, архіви без шифрування, ключ до архіву.
- **Приклад:** `frozen/old_shop/FROZEN.md`, `frozen/old_shop/old_shop_2026-01-31.tar.zst.age`, та сама назва з `.sha256`.

У git лишаються `FROZEN.md` і контрольна сума. Архіви (`*.age`, `*.tar*`) і розпаковану копію у `frozen/<назва>/code/` git
ігнорує, тож другу копію архіву тримайте деінде. Перш ніж видаляти проєкт, спробуйте архів розпакувати.
