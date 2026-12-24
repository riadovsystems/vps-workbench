# legal

Templates of the documents about personal data and about your business: one set for the whole stack. What each one is for and what order
to go in: [Personal data](../../../docs/personal-data.md).

| Template | What it is |
|----------|------------|
| `COMPANY.md` | the card of your business: name, address, numbers |
| `DATA_REGISTER.md` | what personal data you have, where, why and for how long; the log of breaches |
| `CLIENTS.md` | client, their systems, what to sign |
| `DPA.md` | data processing agreement with a client, with annexes |
| `PRIVACY_POLICY.md` | privacy policy of a site or a service |
| `TERMS.md` | terms of service |

Every template also has a Ukrainian version, `*.uk.md`.

- **Put here:** nothing by hand. `python dev/tools/legal_docs.py new` copies the first three into `own/`; the others are made for one client
  or one site, as in the example below. Fill in the copies.
- **Do not fill in the templates themselves:** they are in git and change with updates. `own/` is hidden from git, because it holds your
  details and the names of your clients. The backup of the stack copies it, encrypted.
- **Example:** `python dev/tools/legal_docs.py new dpa --for my_client`.

**These are drafts, not legal advice. Show them to a lawyer in your country before you sign or publish anything.**

---

# legal (українською)

Шаблони документів про персональні дані й про вашу фірму, один набір на весь стек. Навіщо кожен і в якому порядку братися —
[Персональні дані](../../../docs/personal-data.uk.md).

| Шаблон | Що це |
|--------|-------|
| `COMPANY.uk.md` | картка вашої фірми: назва, адреса, номери |
| `DATA_REGISTER.uk.md` | які персональні дані у вас є, де, навіщо й доки; журнал витоків |
| `CLIENTS.uk.md` | клієнт, його системи, що підписати |
| `DPA.uk.md` | договір обробки даних із клієнтом, з додатками |
| `PRIVACY_POLICY.uk.md` | Політика приватності сайту чи сервісу |
| `TERMS.uk.md` | Умови користування |

- **Що сюди класти:** руками — нічого. `python dev/tools/legal_docs.py new --lang uk` копіює перші три в `own/`; решту роблять для одного
  клієнта чи сайту, як у прикладі нижче. Заповнюйте копії.
- **Самих шаблонів не заповнюйте:** вони в git і змінюються з оновленнями. `own/` git не бачить, бо там ваші реквізити й назви клієнтів.
  Бекап стека її копіює, зашифрованою.
- **Приклад:** `python dev/tools/legal_docs.py new dpa --for my_client --lang uk`.

**Це заготовки, а не юридична порада. Перш ніж щось підписати чи опублікувати, покажіть юристу своєї країни.**
