import { config } from './config.js';
import { initDb } from './db.js';
import { createApp } from './app.js';
import { startScheduler } from './scheduler.js';
import { backfillIntents } from './services/conversations.js';
import { initClassifier } from './classifier/index.js';
import { listAgents } from './auth.js';
import { seedSavedReplies } from './services/savedReplies.js';
import { refreshDemoIfStale } from './demo.js';
import { startRetentionJob } from './services/privacy.js';

if (!Number.isFinite(config.retentionDays) || config.retentionDays < 0) {
  console.error('[config] RETENTION_DAYS must be a number of days, 0 or more (0 = off). Not starting.');
  process.exit(1);
}
const db = await initDb();
if (config.sender === 'instagram') {
  // With real customers, unsigned webhooks would let anyone inject fake messages.
  const missing = [!config.appSecret && 'IG_APP_SECRET', !config.instagram.accessToken && 'IG_ACCESS_TOKEN'].filter(Boolean);
  if (missing.length) {
    console.error(`[config] SENDER=instagram needs ${missing.join(' and ')} in server/.env. Not starting.`);
    process.exit(1);
  }
  if (!config.auth) {
    console.error('[config] SENDER=instagram with AUTH=off would expose real customer chats without login. Not starting.');
    process.exit(1);
  }
} else if (!config.appSecret) {
  console.warn('[security] IG_APP_SECRET is empty: webhook signatures are NOT checked (dev only).');
}
if (config.auth && (await listAgents()).length === 0) {
  console.warn('[auth] Login is on but no agent accounts exist. Stop the server and run:  npm run agent -- add <name>');
}

// Load the classifier before anything classifies (demo seed, backfill). Never fails: see initClassifier().
const clfStarted = Date.now();
const clf = await initClassifier();
console.log(clf.backend === 'embedding'
  ? `[classifier] embedding model ${clf.model} loaded in ${Date.now() - clfStarted} ms (threshold ${clf.threshold}, tau_c ${clf.complaintThreshold})`
  : clf.available
    ? `[classifier] TF-IDF model ${clf.analyzer} (trained ${clf.trainedAt}, threshold ${clf.threshold})`
      + (clf.fallback ? ` - FALLBACK, CLASSIFIER=${clf.requested} failed: ${clf.fallback}` : '')
    : `[classifier] keyword rules only (${clf.error})`);

if (config.demoSeed) {
  // DEMO_SEED wipes and reloads the database. Never allow it where real customers could be.
  if (config.sender === 'instagram' || config.auth) {
    console.error('[config] DEMO_SEED=true deletes all conversations; it is only for the public demo. '
      + 'Remove DEMO_SEED when using SENDER=instagram or AUTH=on. Not starting.');
    process.exit(1);
  }
  const reportDemo = (demo) => {
    if (demo) console.log(`[demo] loaded a fresh synthetic demo inbox (${demo.answered + demo.overdue + demo.fresh} chats)`);
  };
  reportDemo(await refreshDemoIfStale());
  // An instance that stays awake (frequent visitors) refreshes too, checked hourly.
  setInterval(() => refreshDemoIfStale().then(reportDemo).catch((err) => console.error('[demo] refresh failed:', err.message)), 3600_000).unref();
}
const seeded = await seedSavedReplies();
if (seeded) console.log(`[saved replies] added ${seeded} starter replies: edit them to match your shop`);

const backfill = await backfillIntents();
if (backfill.messages) {
  console.log(`[classifier] labelled ${backfill.messages} older message(s) in ${backfill.conversations} conversation(s)`);
}

startScheduler();
// Privacy: hourly redaction of old resolved chats when RETENTION_DAYS > 0 (off by default).
startRetentionJob(config.retentionDays);
// Express 5 calls this callback with an error if the port can't be bound (e.g. already in use).
createApp().listen(config.port, (err) => {
  if (err) {
    console.error(`[startup] cannot listen on port ${config.port}: ${err.code ?? err.message}. Is another server already running?`);
    process.exit(1);
  }
  console.log(`DM Manager API on http://localhost:${config.port}  (db: ${db.kind}, sender: ${config.sender})`);
  console.log(`SLA: ${config.slaSeconds}s, reply window: ${config.replyWindowHours}h, login: ${config.auth ? 'on' : 'OFF (demo mode)'}, `
    + `retention: ${config.retentionDays > 0 ? `${config.retentionDays} days` : 'off'}`);
});
