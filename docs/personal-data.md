# Personal data

English | [Українська](personal-data.uk.md)

What to do about the data of people if you run a site, a bot or a system for a client: who is responsible, which documents you need, how to
answer a request and what to do about a breach.

> **This is not legal advice.** The page and the templates help you collect the facts and ask the right questions. Before you sign or
> publish a document, show it to a lawyer in your country. The page is about the GDPR, the law of the European Union; the law of your
> country adds to it, and outside the EU a different one may apply.

## Who you are: controller or processor

Personal data is anything about a person who can be identified: a name, a phone, a Telegram ID, an IP address in a log.

- **Controller:** decides why the data is collected and how it is used.
- **Processor:** handles the data for the controller, on the controller's instructions.

| Situation | You are | What you need |
|-----------|---------|---------------|
| Your own site, bot or service | controller | register of data, privacy policy; terms if people buy or register |
| You host or support a client's system with the data of the client's customers | processor; the client is the controller | a data processing agreement (DPA) with the client, signed before real data gets there |
| Your own service in which clients keep data of their customers | both: controller for the accounts of clients, processor for what they store | all of the above |
| The hosting of your server, a cloud for backups | they are your processor, or a subprocessor if the data is a client's | their agreement: accept it and save a copy |

The role follows from what you really do, not from what the contract calls you. A processor that starts to decide why the data is used
counts as a controller for that (GDPR Art. 28(10)).

## Where to start

1. Copy the first three templates:

   ```bash
   python dev/tools/legal_docs.py new
   ```

   They appear in `dev/docs/legal/own/`. Git does not see this directory; the backup of the stack copies it, encrypted. If you work on your
   computer and not on the server, take care of a copy yourself.
2. Fill in the company card, then the register of data. The register already has rows for what the stack itself stores: Nginx logs,
   fail2ban, the Telegram bot, backups. Check them against your server.
3. For each client, a row in `CLIENTS.md` and an agreement:

   ```bash
   python dev/tools/legal_docs.py new dpa --for my_client
   ```

4. For each site or service of your own, a policy, and terms if needed:

   ```bash
   python dev/tools/legal_docs.py new privacy_policy --for my_shop
   python dev/tools/legal_docs.py new terms --for my_shop
   ```

5. See what is still empty:

   ```bash
   python dev/tools/legal_docs.py check
   ```

   While there are `[FILL: ...]` fields, the command ends with code 1 and the words NOT READY. It checks nothing else: whether what you
   wrote is true, only you know, and whether it is enough, a lawyer does.
6. Show the documents to a lawyer. Then sign or publish.

`--lang uk` gives the Ukrainian version of any template.

### What to ask the lawyer

- Are you a controller or a processor in each row of the register, and is the legal basis right?
- Is the agreement enough for your country and your client, and what about liability?
- The rights of consumers in the terms: withdrawal, refunds, changes.
- Cookies, analytics and mailings: these are in the law of each country.
- How long you must keep invoices and correspondence.
- Transfers outside the European Economic Area, above all Telegram, Cloudflare and AI tools.
- Do you need a data protection officer, a representative in the EU or an impact assessment?

## Annex 2 of the agreement: promise only what works

The list of security measures in `DPA.md` describes what this stack can do and says who turns it on. Some of it works from the start: the
databases listen on 127.0.0.1 only. Some of it only after you do it: SSH with a key only, HTTPS, fail2ban, the backup, which copies nothing
without your key. Check every row on the server on the day of signing.

## Your projects

Every new project gets the rules in `dev/docs/PRIVACY_STANDARD.md`, a page `dev/docs/PRIVACY_REQUESTS.md` to fill in, and a check. The check
is silent until you name the privacy class of the project in its `dev/docs/WORKFLOW.md`; after that it does not let empty fields through.
These rules are in Ukrainian, like the rest of the skeleton.

## A person asks about their data

A person may ask for a copy, a correction, deletion, or to stop the processing. No special form is needed: a message in the chat is a
request too.

1. **Write it down:** a number, the date, what is asked. A table for this is in the register. The answer is due without undue delay and
   within one month at the latest (GDPR Art. 12(3)).
2. **Whose data is it?** If a client is the controller, forward the request to the client within the time set in the agreement and wait for
   instructions.
3. **Make sure it is that person.** If you have reasonable doubts, ask for something that confirms it, and no more than necessary (Art.
   12(6)). A message from the same account or address is often enough.
4. **Find everything:** the database, files, logs, the chat with leads, other services. The register shows where to look.
5. **Do it and answer:** what was done, what stays, why and for how long. It is free of charge, except for clearly unfounded or excessive
   requests (Art. 12(5)).
6. **If you refuse,** say why within the same month, and that the person can complain to the supervisory authority or go to court (Art.
   12(4)).

If the request is complex or there are many, you may take two more months, but tell the person so, with the reason, within the first month.

**Deletion and backups.** Old copies still have the data until their period ends: 14 days by default. Say so in the answer. If you restore a
copy, delete the person again.

## A breach

A breach is not only a theft. A database sent to the wrong person, a lost laptop, data deleted without a copy: all of these count (Art.
4(12)).

**The clock:** the controller notifies the supervisory authority without undue delay and, where feasible, within 72 hours after becoming
aware of the breach (Art. 33(1)). Weekends count. The exception is a breach that is unlikely to be a risk for people. If you are later than
72 hours, notify all the same and give the reasons.

1. **Write down the time** when you learned about it.
2. **Stop it:** close the access, change passwords and tokens, take the site offline if needed. Do not delete logs: copy them, because
   on the server they are kept for 30 days at most.
3. **Find out** whose data, what kind, how many people and records.
4. **If the data is a client's,** tell the client without undue delay, within the time set in the agreement (Art. 33(2)). The client
   notifies the authority. Do not wait until you know everything.
5. **If you are the controller,** notify the authority: what happened, how many people and records, a contact, likely consequences, what you
   have done and will do (Art. 33(3)). What you do not know yet can follow later (Art. 33(4)).
6. **If the risk for people is high,** tell them too, in plain words (Art. 34): what happened, the consequences, what is being done and what
   they can do themselves.
7. **Write it down** in the register, even if there was no need to notify anybody (Art. 33(5)).

Find the page of your authority for such notices now, and write it in the company card.

## What was verified

On 2026-12-24 the articles named on this page and in the templates were compared with the English text of Regulation (EU) 2016/679 from the
Publications Office of the European Union, the source of [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2016/679/oj); so were Directive (EU)
2019/770, Art. 19, and Commission Implementing Decisions (EU) 2021/914 and 2021/915. The database of the Publications Office listed no act
that had amended the GDPR by that day. The European Commission proposed changes to it in November 2025 (COM(2025) 837); check whether they
have been adopted.

**Not verified:**

- laws of individual countries: consumers, cookies, taxes, how long to keep documents;
- the terms of hosting companies, Cloudflare, Telegram, Google and AI services, and which countries have an adequacy decision;
- the Ukrainian wording: there is no official Ukrainian text of the GDPR, the translation is ours;
- two of the three corrections (corrigenda) to the GDPR, of 22 November 2016 and 4 March 2021: their English text was not available;
- the templates themselves: no lawyer has reviewed them.
