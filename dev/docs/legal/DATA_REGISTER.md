# Register of personal data

> **Draft, not legal advice.** Show the finished documents to a lawyer in your country before you sign or publish them.
> Fields to fill in look like `[FILL: what goes here]`. Replace the whole field; write "none" where it does not apply.

What personal data you have, where it is, why and for how long. Everything else rests on this: the privacy policy, answers to people,
agreements with clients. GDPR Art. 30 asks controllers and processors for such a record. The exception for organisations with fewer than
250 people (Art. 30(5)) does not apply if the processing is not occasional, so a working service usually needs the record.

- Last checked against the code and the server: [FILL: date, who]
- Controller for section 1, with contact details: [FILL: name and contact, as in the company card]

## 1. What the stack itself stores

These rows are true for a server started from this repository without changes. Check them against yours.

| Data | Where | Why | Legal basis | Who else receives it | How long |
|------|-------|-----|-------------|----------------------|----------|
| **Nginx logs.** Address (IP), time, page, previous page, browser, name of the site | `logs/nginx/` | security, finding failures | [FILL: usually legitimate interest, Art. 6(1)(f)] | hosting: [FILL: provider, country] | 30 days, if `scripts/setup-host.sh` was run; otherwise they grow without limit |
| **fail2ban.** Addresses that were blocked | `logs/fail2ban/`, volume of the service | protection from password guessing | [FILL: basis] | hosting | logs 30 days; the volume: [FILL: until you delete it, or not used] |
| **System log of the server.** Addresses and names used to log in over SSH | `/var/log/` and the system journal | security | [FILL: basis] | hosting | [FILL: as set on your Ubuntu] |
| **Logs of containers.** Whatever your programs print | Docker | finding failures | [FILL: basis] | hosting | not by days: 3 files of 5 MB per service |
| **Telegram bot.** Your ID; errors, results of backups. Personal data gets there only if your program writes it into an error | the chat in Telegram; `bots/service_bot/.env` | notifications to you | [FILL: basis, or not used] | Telegram | in the chat until you delete it: [FILL: how often you clear it, or auto-delete is on] |
| **Leads from a site form.** Name, contact, task, language, page | not stored on the server; the topic "Leads" of the chat | answering the person | [FILL: basis, or not used] | Telegram | in the chat until you delete it: [FILL: period] |
| **Backups.** All databases, files, settings and `.env`; no logs | `backups/`, encrypted with your key | recovery | the same as for the data itself | hosting | 14 days (`BACKUP_DAYS`), files deleted on the server 30 days (`BACKUP_MIRROR_DAYS`). The newest copy of a database is always kept |
| **Backups outside the server** | [FILL: your computer, cloud, or none] | recovery after losing the server | the same | [FILL: provider, country, or none] | cloud 30 days (`BACKUP_REMOTE_DAYS`); your computer: [FILL: period] |
| **Admin panels.** Your address, list of servers | volume of pgAdmin | access to databases | [FILL: basis, or not used] | none | until you delete it |
| **Google Search Console, GA4** | at Google; reports where you save them | statistics of the site | [FILL: consent, or not used] | Google | [FILL: as set in GA4] |
| **Cloudflare** | at Cloudflare | DNS, tunnel, protection | [FILL: basis, or not used] | Cloudflare: with the tunnel it sees traffic unencrypted | [FILL: by its terms] |
| **AI tools.** Whatever you show them: code, logs, rows of a database | at the provider | development | [FILL: basis, or "personal data is not shown"] | [FILL: provider, plan, agreement] | [FILL: by its terms] |

`loadwatch`, the monitor and the api store no data about people. The api holds addresses that send leads in memory only, to limit their
number.

## 2. What your projects store

One row per kind of data. Details of every project are in its `dev/docs/PRIVACY_REQUESTS.md`.

| Project | Your role | Whose data | What data | Where | Why | Legal basis | Who else receives it | Country outside the EEA, and safeguard | How long |
|---------|-----------|------------|-----------|-------|-----|-------------|----------------------|------------------------------------------|----------|
| [FILL: project] | [FILL: controller or processor] | [FILL: customers, employees, others] | [FILL: name, phone and so on] | [FILL: database, files, service] | [FILL: purpose] | [FILL: Art. 6(1), which point] | [FILL: who] | [FILL: country and safeguard, or none] | [FILL: period and from what] |

- Health, religion, political views, biometrics and other special categories (GDPR Art. 9): [FILL: where they are and on what basis, or
  none]
- Data of children: [FILL: where and from what age, or none]
- Decisions made without a person that seriously affect somebody (GDPR Art. 22): [FILL: which, or none]
- Is an impact assessment needed (GDPR Art. 35): [FILL: no and why, or date of the assessment]

## 3. Security measures

The list with the state of each measure is Annex 2 of the data processing agreement. Where the filled list is: [FILL: file]

## 4. Requests from people

No names here: only the number, dates and result.

| Number | Received | What is asked | Answer due, at most a month | Answered | Result |
|--------|----------|---------------|------------------------------|----------|--------|
| [FILL: first request, or none yet] | | | | | |

## 5. Breaches

Every breach is written down, even one that does not have to be reported (GDPR Art. 33(5)).

| Learned: date and time | What happened | Whose data, how many people and records | Consequences | What was done | Authority told | People told |
|------------------------|---------------|------------------------------------------|--------------|---------------|----------------|-------------|
| [FILL: first breach, or none yet] | | | | | | |

## When to update

A new project, a new kind of data, a new service that receives it, another period, a request, a breach. And once in half a year read the
whole register next to the code.
