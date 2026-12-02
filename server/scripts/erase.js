// Right to erasure: permanently delete one customer's data.
//
//   npm run erase -- <instagram-user-id>          delete everything stored about this customer
//   npm run erase -- @handle                      same, looked up by Instagram username
//   npm run erase -- <id or @handle> --dry-run    show what would be deleted; change nothing
//
// Deletes the contact, their conversation, every message, private note and activity-log entry,
// plus the reminder, assignee and labels stored on those rows, in one transaction. There is no
// undo: run with --dry-run first. Copies outside the database (downloaded CSVs, backups,
// Instagram itself) are not reached; see docs/PRIVACY.md.
//
// With the embedded database (PGlite, the default), stop the API server first: only one
// process may open the database folder at a time. With DATABASE_URL (Postgres) that's not needed.
import { initDb } from '../src/db.js';
import { config } from '../src/config.js';
import { eraseCustomer } from '../src/services/privacy.js';

const args = process.argv.slice(2);
const dryRun = args.includes('--dry-run');
const identifier = args.filter((a) => a !== '--dry-run').join(' ').trim();

if (!identifier) {
  console.log('Usage: npm run erase -- <instagram customer id | @handle> [--dry-run]');
  process.exit(1);
}
if (!config.databaseUrl) {
  console.log('(Embedded database: make sure the API server is stopped.)');
}
const db = await initDb();
try {
  const r = await eraseCustomer(identifier, { dryRun });
  const who = `Instagram id ${r.customer.igUserId}${r.customer.username ? ` (@${r.customer.username})` : ''}`;
  const d = r.deleted;
  console.log(dryRun ? `Dry run: nothing was deleted. Would delete for ${who}:` : `Permanently deleted for ${who}:`);
  console.log(`  contacts:            ${d.contacts}`);
  console.log(`  conversations:       ${d.conversations}  (incl. reminder, assignee, labels, preview)`);
  console.log(`  messages:            ${d.messages}  (incl. intent labels and corrections)`);
  console.log(`  private notes:       ${d.notes}`);
  console.log(`  activity log entries: ${d.statusEvents}`);
  if (!dryRun) {
    console.log('Recorded in app_meta "privacy_erasures" (time and counts only, no customer details).');
    console.log('Also delete any CSV exports or backups that contain this customer.');
  }
} catch (err) {
  console.error(`Error: ${err.message}`);
  process.exitCode = 1;
} finally {
  await db.close();
}
