# seo

Search Console, GA4 and page speed for your sites, read only. Guide: [docs/seo.md](../../../docs/seo.md)
([українською](../../../docs/seo.uk.md)).

- **Put here:** `sites.txt` (copy of `sites.example.txt`) and `.env` (copy of `.env.example`); git ignores both.
- **Do not put here:** the OAuth client and the token; they live in `~/.config/vps-workbench/seo/`.
- **Example:** `python dev/tools/seo/seo.py export --days 28`.

---

# seo (українською)

Search Console, GA4 і швидкість сторінок ваших сайтів, лише читання. Покроково: [docs/seo.uk.md](../../../docs/seo.uk.md).

- **Що сюди класти:** `sites.txt` (копія `sites.example.txt`) і `.env` (копія `.env.example`); обидва git не бачить.
- **Чого не класти:** OAuth-клієнт і токен; їхнє місце — `~/.config/vps-workbench/seo/`.
- **Приклад:** `python dev/tools/seo/seo.py export --days 28`.
