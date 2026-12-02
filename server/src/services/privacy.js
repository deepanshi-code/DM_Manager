// Privacy controls: a retention job for old resolved chats, and right-to-erasure for one customer.
// See docs/PRIVACY.md for what is stored and why.
import { getDb } from '../db.js';
import { config } from '../config.js';

/** Shown in place of message and note text removed by the retention job. */
export const REDACTED_TEXT = '[removed by retention policy]';

const RETENTION_KEY = 'privacy_retention_last_run';
const ERASURE_KEY = 'privacy_erasures';
const ERASURE_LOG_MAX = 100; // keep the audit trail bounded
const RETENTION_BATCH = 200;

// "Last activity" of a conversation = its latest message or its latest real status change
// (e.g. when it was resolved), whichever is later. updated_at is NOT used: merely opening a chat
// bumps it, so an agent browsing old chats would keep postponing their redaction forever.
// Same-status audit rows (reminders, retention itself) don't count as activity.
const LAST_ACTIVITY_SQL = `GREATEST(
    COALESCE(c.last_message_at, c.created_at),
    COALESCE((SELECT max(se.created_at) FROM status_events se
               WHERE se.conversation_id = c.id AND se.from_status IS DISTINCT FROM se.to_status),
             c.created_at))`;

async function writeMeta(q, key, value) {
  await q.query(
    `INSERT INTO app_meta (key, value) VALUES ($1, $2)
     ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()`,
    [key, value],
  );
}

/**
 * Retention: remove the text of RESOLVED conversations whose last activity is older than `days`.
 *
 * Why redact instead of deleting the rows: the reply-time metrics (median reply time, % within
 * SLA, first-reply time, per-agent and saved-reply comparisons, the report CSV) are computed from
 * messages.sent_at / response_seconds / delivery_status / sent_by / saved_reply_id and from the
 * conversation's first_inbound_at / first_response_at. Those are timings and counts, not what the
 * customer said. Deleting rows would silently change historical metrics every hour; blanking the
 * text keeps the numbers stable while removing the content that actually carries personal data
 * (names, phone numbers, addresses, order details typed into the chat, agents' notes about the
 * customer). The predicted/corrected intent labels are kept too: they are categories such as
 * "price" or "delivery", not free text. The customer's Instagram id and username are kept so
 * that the chat still has a thread to attach to; removing those is what erasure is for.
 *
 * Only RESOLVED conversations are touched, checked under a row lock inside the transaction, so a
 * chat the customer reopens concurrently is never redacted. Idempotent: already-redacted messages
 * are skipped. Returns counts; `days <= 0` (the default) does nothing.
 */
export async function applyRetention({ days = config.retentionDays, now = new Date() } = {}) {
  const result = { days, conversations: 0, messages: 0, notes: 0, cutoff: null };
  if (!(days > 0)) return result;
  const cutoff = new Date(now.getTime() - days * 86400_000).toISOString();
  result.cutoff = cutoff;
  const db = getDb();
  let afterId = 0;
  for (;;) {
    const batch = await db.tx(async (q) => {
      const { rows } = await q.query(
        `SELECT c.id FROM conversations c
          WHERE c.status = 'RESOLVED' AND c.id > $2 AND ${LAST_ACTIVITY_SQL} < $1
          ORDER BY c.id LIMIT ${RETENTION_BATCH}
          FOR UPDATE OF c`,
        [cutoff, afterId],
      );
      const ids = rows.map((r) => r.id);
      if (!ids.length) return { ids, done: true };
      const msgs = await q.query(
        `UPDATE messages SET body = $2, error = NULL, redacted_at = $3
          WHERE conversation_id = ANY($1::int[]) AND redacted_at IS NULL
          RETURNING conversation_id`,
        [ids, REDACTED_TEXT, now.toISOString()],
      );
      const notes = await q.query(
        `UPDATE conversation_notes SET body = $2
          WHERE conversation_id = ANY($1::int[]) AND body <> $2
          RETURNING conversation_id`,
        [ids, REDACTED_TEXT],
      );
      const previews = await q.query(
        `UPDATE conversations SET last_message_preview = $2
          WHERE id = ANY($1::int[]) AND last_message_preview IS DISTINCT FROM $2 AND last_message_preview IS NOT NULL
          RETURNING id`,
        [ids, REDACTED_TEXT],
      );
      const changed = new Set([
        ...msgs.rows.map((r) => r.conversation_id),
        ...notes.rows.map((r) => r.conversation_id),
        ...previews.rows.map((r) => r.id),
      ]);
      // Audit on the conversation's own timeline. Contains no text, only that it happened.
      for (const id of changed) {
        await q.query(
          `INSERT INTO status_events (conversation_id, from_status, to_status, actor, reason)
           VALUES ($1, 'RESOLVED', 'RESOLVED', 'system', 'retention_redacted')`,
          [id],
        );
      }
      result.conversations += changed.size;
      result.messages += msgs.rows.length;
      result.notes += notes.rows.length;
      return { ids, done: ids.length < RETENTION_BATCH };
    });
    if (batch.done) break;
    afterId = batch.ids[batch.ids.length - 1];
  }
  await writeMeta(db, RETENTION_KEY, JSON.stringify({
    at: now.toISOString(), days, cutoff,
    conversations: result.conversations, messages: result.messages, notes: result.notes,
  }));
  return result;
}

/** The last retention run's summary (or null), from app_meta. */
export async function lastRetentionRun() {
  const row = (await getDb().query(`SELECT value FROM app_meta WHERE key = $1`, [RETENTION_KEY])).rows[0];
  return row ? JSON.parse(row.value) : null;
}

/** Retention job for the server process: once now, then hourly. Returns the timer (or null when off). */
export function startRetentionJob(days = config.retentionDays) {
  if (!(days > 0)) return null;
  const run = () =>
    applyRetention({ days })
      .then((r) => {
        if (r.conversations) {
          console.log(`[retention] redacted ${r.messages} message(s) and ${r.notes} note(s) in ${r.conversations} resolved conversation(s) older than ${days} day(s)`);
        }
      })
      .catch((err) => console.error('[retention] run failed:', err.message));
  run();
  return setInterval(run, 3600_000).unref();
}

/**
 * Find the customer for an erasure request: "@handle" matches the username (case-insensitive);
 * anything else matches the Instagram-scoped user id first, then the username.
 * Throws if nothing or more than one customer matches.
 */
export async function findCustomer(identifier, q = getDb()) {
  const raw = String(identifier ?? '').trim();
  if (!raw) throw new Error('Give an Instagram customer id or @handle');
  const byHandle = raw.startsWith('@');
  const handle = byHandle ? raw.slice(1) : raw;
  let rows = [];
  if (!byHandle) {
    rows = (await q.query(`SELECT id, ig_user_id, username FROM contacts WHERE ig_user_id = $1`, [raw])).rows;
  }
  if (!rows.length && handle) {
    rows = (await q.query(
      `SELECT id, ig_user_id, username FROM contacts WHERE lower(username) = lower($1) ORDER BY id`,
      [handle],
    )).rows;
  }
  if (!rows.length) throw new Error(`No customer found for "${raw}"`);
  if (rows.length > 1) {
    throw new Error(`"${raw}" matches ${rows.length} customers (Instagram ids: ${rows.map((r) => r.ig_user_id).join(', ')}); `
      + 'run again with the exact Instagram id');
  }
  return rows[0];
}

/**
 * Right to erasure: permanently delete everything stored about one customer, in one transaction.
 * Tables keyed to a customer (see schema.sql): contacts -> conversations -> messages,
 * status_events, conversation_notes. Reminders, assignee, labels (intent, priority, corrections)
 * and the preview are columns of those rows, so they go with them. saved_replies, agents,
 * sessions and app_meta are not about customers and are not touched.
 *
 * With `dryRun`, counts what would be deleted and changes nothing.
 * The audit entry in app_meta records only the time and counts, never who was erased or what
 * they wrote (keeping their id in an erasure log would itself retain their personal data).
 */
export async function eraseCustomer(identifier, { dryRun = false, now = new Date() } = {}) {
  return getDb().tx(async (q) => {
    const contact = await findCustomer(identifier, q);
    const convIds = (await q.query(
      `SELECT id FROM conversations WHERE contact_id = $1 FOR UPDATE`, [contact.id],
    )).rows.map((r) => r.id);
    const count = async (table) =>
      (await q.query(`SELECT count(*)::int AS n FROM ${table} WHERE conversation_id = ANY($1::int[])`, [convIds])).rows[0].n;
    const counts = {
      contacts: 1,
      conversations: convIds.length,
      messages: await count('messages'),
      notes: await count('conversation_notes'),
      statusEvents: await count('status_events'),
    };
    const summary = { dryRun, customer: { igUserId: contact.ig_user_id, username: contact.username }, deleted: counts };
    if (dryRun) return summary;

    // Children first: the foreign keys have no ON DELETE CASCADE.
    const del = async (sql) => (await q.query(sql, [convIds])).rows.length;
    const deleted = {
      notes: await del(`DELETE FROM conversation_notes WHERE conversation_id = ANY($1::int[]) RETURNING id`),
      statusEvents: await del(`DELETE FROM status_events WHERE conversation_id = ANY($1::int[]) RETURNING id`),
      messages: await del(`DELETE FROM messages WHERE conversation_id = ANY($1::int[]) RETURNING id`),
      conversations: await del(`DELETE FROM conversations WHERE id = ANY($1::int[]) RETURNING id`),
      contacts: (await q.query(`DELETE FROM contacts WHERE id = $1 RETURNING id`, [contact.id])).rows.length,
    };

    await q.query(`INSERT INTO app_meta (key, value) VALUES ($1, '[]') ON CONFLICT (key) DO NOTHING`, [ERASURE_KEY]);
    const logRow = (await q.query(`SELECT value FROM app_meta WHERE key = $1 FOR UPDATE`, [ERASURE_KEY])).rows[0];
    let log = [];
    try { log = JSON.parse(logRow.value); } catch { log = []; }
    log.push({ at: now.toISOString(), ...deleted });
    await writeMeta(q, ERASURE_KEY, JSON.stringify(log.slice(-ERASURE_LOG_MAX)));
    return { ...summary, deleted };
  });
}

/** Erasure audit entries (time + counts only), oldest first. */
export async function erasureLog() {
  const row = (await getDb().query(`SELECT value FROM app_meta WHERE key = $1`, [ERASURE_KEY])).rows[0];
  return row ? JSON.parse(row.value) : [];
}
