// Privacy features: retention (RETENTION_DAYS) and right to erasure (npm run erase).
import { test, before } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { initDb, getDb } from '../src/db.js';
import { config } from '../src/config.js';
import { setSender } from '../src/senders/index.js';
import {
  ingestInbound,
  sendReply,
  updateStatus,
  markRead,
  correctIntent,
  getConversation,
  getStats,
  exportLabelsCsv,
} from '../src/services/conversations.js';
import { addNote, setReminder, conversationDetails, exportReportCsv } from '../src/services/workspace.js';
import {
  REDACTED_TEXT,
  applyRetention,
  lastRetentionRun,
  eraseCustomer,
  erasureLog,
} from '../src/services/privacy.js';

const uid = () => `pv_${crypto.randomUUID().slice(0, 8)}`;
const mid = () => `m_${crypto.randomUUID()}`;
const DAY = 86400_000;

before(async () => {
  await initDb({ dataDir: 'memory://' });
  setSender({ send: async () => ({ mid: mid() }) });
  config.auth = false;
});

/** Move every timestamp of a conversation `days` into the past, as if it happened back then. */
async function backdate(conversationId, days) {
  const db = getDb();
  const shift = `${days} days`;
  await db.query(
    `UPDATE conversations SET
       first_inbound_at = first_inbound_at - $2::interval, first_response_at = first_response_at - $2::interval,
       last_customer_message_at = last_customer_message_at - $2::interval,
       last_message_at = last_message_at - $2::interval, needs_reply_since = needs_reply_since - $2::interval,
       created_at = created_at - $2::interval
     WHERE id = $1`,
    [conversationId, shift],
  );
  await db.query(`UPDATE messages SET sent_at = sent_at - $2::interval WHERE conversation_id = $1`, [conversationId, shift]);
  await db.query(`UPDATE status_events SET created_at = created_at - $2::interval WHERE conversation_id = $1`, [conversationId, shift]);
  await db.query(`UPDATE conversation_notes SET created_at = created_at - $2::interval WHERE conversation_id = $1`, [conversationId, shift]);
}

/** A customer message, an agent reply 5 minutes later, optionally a note, then resolved. */
async function resolvedChat({ text = 'my number is 98765 43210, order #12345', note = 'Customer lives in Dehradun' } = {}) {
  const igUserId = uid();
  const { conversationId } = await ingestInbound({ igUserId, mid: mid(), text, timestamp: Date.now() - 5 * 60_000 });
  await sendReply(conversationId, 'Thanks, your order ships today', 'Asha');
  if (note) await addNote(conversationId, note, 'Asha');
  await updateStatus(conversationId, 'RESOLVED', 'Asha');
  return { igUserId, conversationId };
}

const bodies = async (conversationId) =>
  (await getDb().query(`SELECT body FROM messages WHERE conversation_id = $1 ORDER BY id`, [conversationId])).rows.map((r) => r.body);
const noteBodies = async (conversationId) =>
  (await getDb().query(`SELECT body FROM conversation_notes WHERE conversation_id = $1`, [conversationId])).rows.map((r) => r.body);

test('retention is off by default and does nothing', async () => {
  assert.equal(config.retentionDays, 0);
  const { conversationId } = await resolvedChat();
  await backdate(conversationId, 400);
  const r = await applyRetention(); // uses config.retentionDays
  assert.equal(r.conversations, 0);
  assert.equal(r.messages, 0);
  assert.ok(!(await bodies(conversationId)).includes(REDACTED_TEXT));
  assert.equal(await lastRetentionRun(), null); // a disabled job doesn't even write a run record
});

test('retention redacts text and notes of old RESOLVED chats only, keeping timestamps', async () => {
  const oldResolved = await resolvedChat();
  const recentResolved = await resolvedChat();
  // Old but not resolved: an open chat and one waiting on the customer, both must stay intact.
  const oldOpen = await ingestInbound({ igUserId: uid(), mid: mid(), text: 'is this still available?' });
  await markRead(oldOpen.conversationId, 'Rohan');
  await addNote(oldOpen.conversationId, 'Call back about the blue kurta', 'Rohan');
  const oldWaiting = await ingestInbound({ igUserId: uid(), mid: mid(), text: 'price?' });
  await sendReply(oldWaiting.conversationId, '499', 'Rohan');
  const freshNew = await ingestInbound({ igUserId: uid(), mid: mid(), text: 'hi, my address is 12 Rajpur Road' });

  for (const id of [oldResolved.conversationId, oldOpen.conversationId, oldWaiting.conversationId]) await backdate(id, 45);
  const before = (await getConversation(oldResolved.conversationId)).messages;

  const r = await applyRetention({ days: 30 });
  assert.ok(r.conversations >= 1);

  // The old resolved chat: text gone, everything that metrics use is unchanged.
  const after = await getConversation(oldResolved.conversationId);
  assert.ok(after.messages.every((m) => m.body === REDACTED_TEXT));
  assert.equal(after.last_message_preview, REDACTED_TEXT);
  assert.deepEqual(await noteBodies(oldResolved.conversationId), [REDACTED_TEXT]);
  assert.deepEqual(
    after.messages.map((m) => [m.direction, new Date(m.sent_at).getTime(), m.response_seconds, m.sent_by, m.delivery_status, m.intent]),
    before.map((m) => [m.direction, new Date(m.sent_at).getTime(), m.response_seconds, m.sent_by, m.delivery_status, m.intent]),
  );
  assert.equal(after.status, 'RESOLVED');
  const details = await conversationDetails(oldResolved.conversationId);
  assert.deepEqual(details.orderNumbers, []); // nothing left to extract
  assert.ok(details.activity.some((e) => e.reason === 'retention_redacted' && e.actor === 'system'));

  // Untouched: recently resolved, old open, old waiting, brand-new.
  for (const id of [recentResolved.conversationId, oldOpen.conversationId, oldWaiting.conversationId, freshNew.conversationId]) {
    assert.ok(!(await bodies(id)).includes(REDACTED_TEXT), `conversation ${id} was redacted`);
    assert.ok(!(await noteBodies(id)).includes(REDACTED_TEXT));
    assert.notEqual((await getConversation(id)).last_message_preview, REDACTED_TEXT);
  }
  assert.deepEqual(await noteBodies(oldOpen.conversationId), ['Call back about the blue kurta']);

  // Audit record: counts only.
  const run = await lastRetentionRun();
  assert.equal(run.days, 30);
  assert.equal(run.conversations, r.conversations);
  assert.ok(!JSON.stringify(run).includes('98765'));

  // Running again changes nothing (idempotent), and redacted text never reaches the training CSV.
  const again = await applyRetention({ days: 30 });
  assert.equal(again.conversations, 0);
  assert.equal(again.messages, 0);
  assert.ok(!(await exportLabelsCsv()).includes(REDACTED_TEXT));
});

test('a chat resolved recently is kept even if its last message is old (resolution counts as activity)', async () => {
  const igUserId = uid();
  const { conversationId } = await ingestInbound({ igUserId, mid: mid(), text: 'need a refund' });
  await sendReply(conversationId, 'Sure, sharing the steps', 'Meera');
  await backdate(conversationId, 60);
  await updateStatus(conversationId, 'RESOLVED', 'Meera'); // resolved today
  await applyRetention({ days: 30 });
  assert.ok(!(await bodies(conversationId)).includes(REDACTED_TEXT));
  // ...and is redacted once the resolution itself is old enough.
  await applyRetention({ days: 30, now: new Date(Date.now() + 31 * DAY) });
  assert.ok((await bodies(conversationId)).every((b) => b === REDACTED_TEXT));
});

test('reply-time metrics and the report CSV are identical before and after redaction', async () => {
  const chats = [await resolvedChat(), await resolvedChat({ note: null }), await resolvedChat()];
  for (const c of chats) await backdate(c.conversationId, 90);
  const statsBefore = await getStats();
  const reportBefore = await exportReportCsv();

  const r = await applyRetention({ days: 30 });
  assert.ok(r.conversations >= chats.length);

  const statsAfter = await getStats();
  for (const key of ['replies', 'repliesWithinSlaPct', 'medianResponseSeconds', 'medianFirstResponseSeconds', 'counts', 'templates', 'labels']) {
    assert.deepEqual(statsAfter[key], statsBefore[key], `getStats().${key} changed`);
  }
  assert.ok(statsAfter.replies > 0 && statsAfter.medianResponseSeconds !== null);
  assert.equal(await exportReportCsv(), reportBefore);
});

test('erasure removes every row for that customer and nothing else', async () => {
  const db = getDb();
  const keep = await resolvedChat({ note: 'other customer note' });
  const igUserId = uid();
  const { conversationId } = await ingestInbound({
    igUserId, username: 'priya_erase_me', mid: mid(), text: 'my phone is 99999 11111', timestamp: Date.now() - 60_000,
  });
  await markRead(conversationId, 'Asha');
  await sendReply(conversationId, 'We will call you', 'Asha');
  await ingestInbound({ igUserId, mid: mid(), text: 'also check order #55555' });
  await addNote(conversationId, 'VIP customer, address in notes', 'Asha');
  await setReminder(conversationId, new Date(Date.now() + DAY).toISOString(), 'Asha');
  const inboundId = (await getConversation(conversationId)).messages.find((m) => m.direction === 'INBOUND').id;
  await correctIntent(inboundId, 'order_status', 'Asha');

  const tables = ['contacts', 'conversations', 'messages', 'conversation_notes', 'status_events', 'saved_replies', 'agents', 'sessions'];
  const totals = async () => Object.fromEntries(await Promise.all(tables.map(async (t) =>
    [t, (await db.query(`SELECT count(*)::int AS n FROM ${t}`)).rows[0].n])));
  const before = await totals();
  const mine = async (table) => (await db.query(`SELECT count(*)::int AS n FROM ${table} WHERE conversation_id = $1`, [conversationId])).rows[0].n;
  const expected = { messages: await mine('messages'), notes: await mine('conversation_notes'), statusEvents: await mine('status_events') };
  assert.equal(expected.messages, 3);
  assert.equal(expected.notes, 1);
  assert.ok(expected.statusEvents >= 2);

  const r = await eraseCustomer('@PRIYA_erase_me'); // handle lookup is case-insensitive
  assert.equal(r.dryRun, false);
  assert.equal(r.customer.igUserId, igUserId);
  assert.deepEqual(r.deleted, { contacts: 1, conversations: 1, ...expected });

  const after = await totals();
  assert.equal(after.contacts, before.contacts - 1);
  assert.equal(after.conversations, before.conversations - 1);
  assert.equal(after.messages, before.messages - expected.messages);
  assert.equal(after.conversation_notes, before.conversation_notes - expected.notes);
  assert.equal(after.status_events, before.status_events - expected.statusEvents);
  for (const t of ['saved_replies', 'agents', 'sessions']) assert.equal(after[t], before[t], `${t} changed`);

  // No trace left anywhere, the other customer is intact, and the audit log has no identifiers.
  assert.equal((await db.query(`SELECT count(*)::int AS n FROM contacts WHERE ig_user_id = $1`, [igUserId])).rows[0].n, 0);
  for (const t of ['messages', 'conversation_notes', 'status_events']) assert.equal(await mine(t), 0);
  assert.equal((await db.query(`SELECT count(*)::int AS n FROM messages WHERE body LIKE '%99999 11111%'`)).rows[0].n, 0);
  assert.equal((await getConversation(keep.conversationId)).messages.length, 2);
  assert.deepEqual(await noteBodies(keep.conversationId), ['other customer note']);
  const log = await erasureLog();
  assert.deepEqual(log.at(-1), { at: log.at(-1).at, ...r.deleted });
  const rawLog = JSON.stringify(log);
  assert.ok(!rawLog.includes(igUserId) && !rawLog.includes('priya') && !rawLog.includes('99999'));

  // A second request for the same customer finds nothing.
  await assert.rejects(eraseCustomer(igUserId), /No customer found/);
});

test('erasure by Instagram id; a dry run reports the same counts and deletes nothing', async () => {
  const db = getDb();
  const { igUserId, conversationId } = await resolvedChat();
  const snapshot = async () => (await db.query(
    `SELECT (SELECT count(*) FROM contacts)::int AS c, (SELECT count(*) FROM conversations)::int AS v,
            (SELECT count(*) FROM messages)::int AS m, (SELECT count(*) FROM conversation_notes)::int AS n,
            (SELECT count(*) FROM status_events)::int AS s, (SELECT count(*) FROM app_meta)::int AS a`,
  )).rows[0];
  const logBefore = await erasureLog();
  const before = await snapshot();

  const dry = await eraseCustomer(igUserId, { dryRun: true });
  assert.equal(dry.dryRun, true);
  assert.equal(dry.deleted.contacts, 1);
  assert.equal(dry.deleted.messages, 2);
  assert.equal(dry.deleted.notes, 1);
  assert.deepEqual(await snapshot(), before);
  assert.deepEqual(await erasureLog(), logBefore); // a dry run is not an erasure
  assert.equal((await getConversation(conversationId)).messages.length, 2);

  const real = await eraseCustomer(igUserId);
  assert.deepEqual(real.deleted, dry.deleted);
  await assert.rejects(getConversation(conversationId), /not found/);
});

test('erasure refuses ambiguous or unknown identifiers and changes nothing', async () => {
  await ingestInbound({ igUserId: uid(), username: 'same_name', mid: mid(), text: 'hi' });
  await ingestInbound({ igUserId: uid(), username: 'same_name', mid: mid(), text: 'hello' });
  const count = async () => (await getDb().query(`SELECT count(*)::int AS n FROM contacts`)).rows[0].n;
  const n = await count();
  await assert.rejects(eraseCustomer('@same_name'), /matches 2 customers/);
  await assert.rejects(eraseCustomer('@nobody_here'), /No customer found/);
  await assert.rejects(eraseCustomer('  '), /Give an Instagram/);
  assert.equal(await count(), n);
});
