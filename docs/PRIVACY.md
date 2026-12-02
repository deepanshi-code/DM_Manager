# Privacy and data handling

DM Manager stores Instagram direct messages so a small team can answer them. This page says
what is stored, why, where, for how long, and how to delete it. It describes the code in
`server/src/schema.sql`, `server/src/services/privacy.js` and `server/scripts/erase.js`.

## What personal data is stored

All data lives in one PostgreSQL database (tables from `server/src/schema.sql`).

| Table | Fields with personal data | Why |
|---|---|---|
| `contacts` | `ig_user_id` (Instagram-scoped id of the customer), `username` (Instagram handle, looked up once), `created_at` | Identify which thread a message belongs to and show a readable name. |
| `conversations` | `contact_id`; `last_message_preview` (start of the latest message); `assignee`, `remind_at`, `remind_set_by`; timing fields (`first_inbound_at`, `first_response_at`, `last_customer_message_at`, `last_message_at`, `needs_reply_since`, `overdue_at`); labels (`intent`, `priority`, `customer_chasing`) | The inbox list, the "needs reply" / overdue guarantee, Meta's 24-hour reply window, follow-up reminders. |
| `messages` | `body` (the message text, or `[attachment]`; images are not downloaded), `platform_message_id`, `sent_at`, `direction`, `sent_by`, `response_seconds`, `error`, intent labels and corrections (`intent*`), `saved_reply_id`, `redacted_at` | The conversation itself; reply-time metrics; classifier labels. |
| `conversation_notes` | `body` (free text written by agents about the customer), `author`, `created_at` | Private team notes. |
| `status_events` | `conversation_id`, `actor`, `reason`, status change, `created_at` | Activity log / audit of who did what. Contains no message text. |
| `agents` | `name`, `password_hash` (scrypt with a per-password salt), `active` | Staff accounts. |
| `sessions` | `token_hash` (SHA-256 of the session token), `agent_id`, `expires_at` | Logged-in agents. |
| `saved_replies` | reply templates, `created_by` | Not about customers. |
| `app_meta` | key/value metadata (demo marker, retention and erasure audit, see below) | Contains no customer data. |

Free text (`messages.body`, `conversations.last_message_preview`, `conversation_notes.body`) is
where customers' phone numbers, addresses, order numbers and names usually end up. Treat the
whole database as personal data.

Outside the database:

- **Browser**: `localStorage` keeps only UI preferences (selected agent name in demo mode,
  auto-advance, alerts, panel open). No message content.
- **Server logs**: errors may include a message id (`mid`) or an Instagram id; message text is not
  logged on purpose.
- **Exports** you download (`labels.csv`, `report.csv`) and database backups are copies that
  this app cannot delete later.

## Who can see it (access control)

- With `AUTH=on` (default; required with `SENDER=instagram`, the server refuses to start
  otherwise) every `/api` request needs an agent login. Accounts are created from the command line
  (`npm run agent -- add <name>`); passwords are generated, stored only as scrypt hashes, and login
  attempts are throttled.
- Sessions are random 256-bit tokens in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over HTTPS);
  only their SHA-256 is stored, they expire after `SESSION_HOURS` (default 12), and resetting or
  disabling an agent signs them out everywhere.
- All agents see all conversations: there are no per-agent permissions. Give accounts only to
  people who need them and disable accounts of people who leave (`npm run agent -- disable <name>`).
- `AUTH=off` is a demo mode for synthetic data only.
- API responses are sent with `Cache-Control: no-store`, so browsers and proxies do not keep copies.

## Secrets

`IG_ACCESS_TOKEN`, `IG_APP_SECRET`, `IG_VERIFY_TOKEN` and `DATABASE_URL` are read from
`server/.env` (git-ignored) or the hosting provider's environment settings, never from the code.
When `IG_APP_SECRET` is set (required with `SENDER=instagram`), webhooks are rejected unless they
carry a valid `X-Hub-Signature-256`; with it empty (local development only) signatures are not checked.
Do not paste these values into chats, screenshots or issue trackers; rotate them in the Meta app
settings if they leak.

## How long data is kept: `RETENTION_DAYS`

Default `0`: nothing is removed automatically.

With `RETENTION_DAYS=N` (N > 0) the server runs a job at startup and then every hour that, for every
conversation that is **RESOLVED** and whose last activity is more than N days old:

- replaces `messages.body` and `conversation_notes.body` with `[removed by retention policy]`,
  clears `messages.error`, sets `messages.redacted_at`;
- replaces `conversations.last_message_preview` with the same placeholder;
- adds an activity entry (`actor = system`, `reason = retention_redacted`) to `status_events`.

"Last activity" is the later of the latest message and the latest status change (e.g. when it was
resolved). Simply opening an old chat does not count. Conversations that are NEW, OPEN or
WAITING_ON_CUSTOMER are never touched, however old.

What is **kept**: timestamps, direction, `sent_by`, `response_seconds`, delivery status, intent
labels, the contact's Instagram id and username. This is deliberate: reply-time metrics, the
dashboard numbers and `report.csv` keep working and do not change when old text is removed.
Text is the part that carries most personal detail; timings and categories are what the metrics
need. If a customer writes again, the chat reopens with the old messages still blanked. Blanked
messages are excluded from `labels.csv` (classifier training data).

Each run writes a summary (time, N, cutoff, counts) to `app_meta` under
`privacy_retention_last_run`.

The hosted demo (`render.yaml`) does not set `RETENTION_DAYS`: it holds only synthetic data that is
reloaded every 6 hours anyway.

## Erasure on request

To delete everything about one customer (for example when they ask):

```bash
npm run erase -- @their_handle --dry-run     # shows what would be deleted, changes nothing
npm run erase -- @their_handle               # deletes permanently
npm run erase -- 17841400000000000           # or by Instagram-scoped id
```

With the embedded database (PGlite) stop the API server first; with `DATABASE_URL` it can run
while the server is up.

In one transaction it deletes the `contacts` row, the `conversations` row (with its reminder,
assignee, labels and preview), all `messages` (with intent labels and corrections), all
`conversation_notes` and all `status_events` of that conversation, then prints the counts.
A `@handle` that matches more than one customer is refused; use the Instagram id instead.
Nothing is deleted from `agents`, `sessions`, `saved_replies` or other customers.

The erasure is recorded in `app_meta` under `privacy_erasures` (time and row counts only, last 100
entries). The customer's id, handle and messages are not recorded, because an erasure log that
names the person would itself keep their data. Keep your own record of the request (date, how
identity was confirmed) outside the app if you need one.

Not reached by `npm run erase`:

- the messages on Instagram itself (the customer and the shop still see them there);
- CSV files already downloaded, and database backups (delete or let them expire per your backup
  policy);
- copies of messages placed in `ml/data/real/` for classifier work (git-ignored; delete by hand).

If the same person writes again later, they are stored again as a new customer.

## What the report CSV contains

`report.csv` (`/api/report.csv`) has one row per conversation: id, username, status, intent,
priority, assignee, first message / first reply times, counts and reply times. It contains **no
message text and no notes**. It still contains the customer's username, so it is personal data.

`labels.csv` (`/api/labels.csv`) **does** contain customer message text (it is classifier training
data). Anonymise it (`ml/anonymize.py`) before it leaves the business.

## Relation to India's Digital Personal Data Protection Act, 2023

This is a general orientation, **not legal advice**, and it does not claim that using DM Manager
makes a business compliant. The business that operates the inbox decides why and how messages are
processed and is responsible for meeting the law; take advice from a qualified professional and
read the Act and its rules yourself.

In general terms, the Act expects that:

- **Consent and notice**: personal data is processed for a lawful purpose, with the person's
  consent or another ground the law allows, and people are told what is collected and why. A
  customer who messages a shop expects a reply; the shop should still say (e.g. in its profile or
  a privacy notice) that messages are handled by its team using a tool like this.
- **Purpose limitation and minimisation**: data is used only for the purpose it was collected for
  and kept no longer than needed. This app uses messages to answer customers and to measure reply
  times. `RETENTION_DAYS` limits how long message text is kept; pick a value that fits your
  returns/complaints period. Do not reuse chats for unrelated marketing without a proper basis.
- **Rights of the person, including erasure**: people can ask for their data to be corrected or
  erased. `npm run erase` deletes a customer's data from this app; copies listed above have to be
  handled separately.
- **Reasonable security safeguards**: login on, hashed passwords and session tokens, signed
  webhooks, secrets outside the code, HTTPS for any real deployment, few accounts, and prompt
  removal of leavers' access. A personal data breach may have to be reported; know who would do
  that before it happens.
