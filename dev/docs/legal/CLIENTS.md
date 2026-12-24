# Clients: whose data it is and what to sign

> **Draft, not legal advice.** Show the finished documents to a lawyer in your country before you sign or publish them.
> Fields to fill in look like `[FILL: what goes here]`. Replace the whole field; write "none" where it does not apply.

One row per system. If two systems of a client differ in what they store, they get two rows. No client systems yet: delete the row and
write "none".

| Client (legal name, country) | System | People in it | Client's role | Your role | Subprocessors | Terms of work signed | DPA signed | Contact for data questions |
|------------------------------|--------|--------------|---------------|-----------|---------------|----------------------|------------|----------------------------|
| [FILL: client] | [FILL: directory in `sites/` or `bots/`] | [FILL: customers, employees, others] | [FILL: controller, or other] | [FILL: processor, or other] | [FILL: hosting and others] | [FILL: date, version] | [FILL: date, version] | [FILL: name, address] |

## Before the first real data gets into a client's system

1. Find out who decides why the data is collected and what happens to it. Usually that is the client: then the client is the controller
   and you are the processor.
2. Ask the client for their full legal name, address and contact person. Do not guess them.
3. Make the agreement: `python dev/tools/legal_docs.py new dpa --for my_client`. If the client has an agreement of their own, a lawyer
   compares it with GDPR Art. 28(3).
4. Agree on the subprocessors: hosting, cloud for backups, mail, AI tools.
5. Sign it, **then** load real data. Until then, only made-up data.
6. Write the dates in the table.

## When the work ends

- Return or delete the data, whichever the client chooses (GDPR Art. 28(3)(g)), and write down when: [FILL: client, date, what was done; or
  none]
- Close access: databases, server, repositories, bots.
- Copies in backups disappear when their period ends. Tell the client the date.
