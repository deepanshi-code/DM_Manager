// End-to-end tests for the dashboard (/app) against a real server with the synthetic demo inbox.
// All tests share one freshly seeded database (see e2e/start-server.mjs) and run in file order,
// so each test picks its own chats and only checks what it changed.
import { test, expect } from '@playwright/test';

async function apiMeta(request) {
  return (await request.get('/api/meta')).json();
}

async function apiList(request, params = {}) {
  const res = await request.get(`/api/conversations?${new URLSearchParams({ filter: 'NEEDS_REPLY', ...params })}`);
  expect(res.ok()).toBeTruthy();
  return res.json();
}

const nameOf = (c) => c.username ?? c.ig_user_id;
const conversations = (page) => page.getByRole('region', { name: 'Conversations' });
const rows = (page) => conversations(page).locator('ul.rows > li');
const rowNamed = (page, name) => rows(page).filter({ has: page.getByRole('checkbox', { name: `Select ${name}`, exact: true }) });
const thread = (page, name) => page.getByRole('region', { name: `Conversation with ${name}`, exact: true });
const threadHeading = (page, name) => thread(page, name).getByRole('heading', { level: 2, name, exact: true });
const toast = (page) => page.locator('.toast-region');

/** Open the dashboard and wait until the To reply list has rendered. */
async function openInbox(page) {
  await page.goto('/app');
  await expect(rows(page).first()).toBeVisible();
}

/** Click a row and wait for its conversation to be on screen. */
async function openRow(page, row) {
  const name = (await row.locator('.row-name').innerText()).trim();
  await row.locator('button.row').click();
  await expect(threadHeading(page, name)).toBeVisible();
  return name;
}

/** Move focus out of any text box, so single-key shortcuts reach the app. */
async function blur(page) {
  await page.evaluate(() => document.activeElement?.blur());
}

test('inbox loads and To reply lists overdue chats first', async ({ page, request }) => {
  await openInbox(page);
  await expect(page.getByRole('button', { name: /^To reply/ })).toHaveAttribute('aria-pressed', 'true');

  const items = await apiList(request);
  expect(items.length).toBeGreaterThan(5);
  // Server order: overdue (non-spam) first, then priority, then longest wait.
  const jump = items.map((c) => c.is_overdue && c.priority !== 'LOW');
  const firstNot = jump.indexOf(false);
  expect(firstNot).toBeGreaterThan(0); // the demo has overdue chats, and they lead the list
  expect(jump.slice(firstNot).every((x) => !x)).toBe(true);

  // The UI shows the same order, with the overdue chats marked as such.
  const domNames = (await rows(page).locator('.row-name').allInnerTexts()).map((s) => s.trim());
  expect(domNames.slice(0, 10)).toEqual(items.slice(0, 10).map(nameOf));
  for (let i = 0; i < firstNot; i += 1) {
    await expect(rows(page).nth(i).locator('.row-time')).toContainText('Overdue, waiting');
  }
  await expect(rows(page).nth(firstNot).locator('.row-time')).not.toContainText('Overdue');
});

test('saved reply with key 1, fill the placeholder, send', async ({ page }) => {
  await openInbox(page);
  // A price question, so the first suggestion is the "Price" reply with a [price] placeholder.
  await conversations(page).getByLabel('Filter by message type').selectOption('price');
  await expect(rows(page).first()).toBeVisible();
  const name = await openRow(page, rows(page).first());
  const view = thread(page, name);

  // Stay on this chat after sending, so the sent message can be checked.
  await view.getByRole('checkbox', { name: 'Open next chat after sending' }).setChecked(false, { force: true });

  await blur(page);
  await page.keyboard.press('1');
  const box = view.getByLabel(`Reply to ${name}`);
  await expect(box).toHaveValue(/\[price\]/);
  await expect(view.getByText('From a saved reply')).toBeVisible();

  // The placeholder is selected, so typing replaces it.
  await expect.poll(() => box.evaluate((el) => el.value.slice(el.selectionStart, el.selectionEnd))).toBe('[price]');
  await page.keyboard.type('499');
  await expect(box).toHaveValue(/₹499/);
  await expect(box).not.toHaveValue(/\[|\]/);
  const text = await box.inputValue();

  await view.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(toast(page)).toContainText(`Reply sent to ${name}`);
  await expect(box).toHaveValue('');
  const sent = view.locator('li.msg.out').filter({ hasText: text });
  await expect(sent).toHaveCount(1);
  await expect(sent).toHaveClass(/\bsent\b/);
  await expect(sent).toContainText('saved reply (edited)');
  await expect(sent).not.toContainText('sending…');
});

test('resolve with e, then Undo brings the chat back', async ({ page }) => {
  await openInbox(page);
  const name = await openRow(page, rows(page).first());

  await blur(page);
  await page.keyboard.press('e');
  await expect(toast(page)).toContainText(`Resolved ${name}`);
  await expect(rowNamed(page, name)).toHaveCount(0); // left the To reply list

  await toast(page).getByRole('button', { name: 'Undo' }).click();
  // Undo reopens it, opens it again, and it is back in To reply with its reply timer.
  await expect(threadHeading(page, name)).toBeVisible();
  const view = thread(page, name);
  await expect(view.locator('.fact-status')).toContainText('Open');
  await expect(view.locator('.thread-facts').getByText(/^Waiting /)).toBeVisible();
  await expect(rowNamed(page, name)).toHaveCount(1);
});

test('correct a message type label from the message bubble', async ({ page, request }) => {
  await openInbox(page);
  const name = await openRow(page, rows(page).nth(1));
  const view = thread(page, name);
  const firstIn = view.locator('li.msg.in').first();

  const tag = firstIn.getByLabel(/^Message type/);
  const current = await tag.inputValue();
  const target = current === 'complaint' ? 'price' : 'complaint';
  await tag.selectOption(target);

  const agent = (await apiMeta(request)).agents[0];
  const label = firstIn.locator('label.intent-tag');
  await expect(label).toHaveClass(/\bcorrected\b/);
  await expect(label).toHaveAttribute('title', new RegExp(`^Corrected by ${agent} `));
  await expect(tag).toHaveValue(target);
});

test('set a follow-up reminder and add a team note', async ({ page }) => {
  await openInbox(page);
  const name = await openRow(page, rows(page).nth(2));
  const details = page.getByRole('complementary', { name: 'Conversation details' });
  await expect(details).toBeVisible();

  await details.getByRole('button', { name: 'In 1 hour' }).click();
  await expect(toast(page)).toContainText(`Reminder set: follow up with ${name}`);
  await expect(details.getByText(/^set by /)).toBeVisible();
  await expect(details.getByRole('button', { name: 'Clear' })).toBeVisible();
  await expect(rowNamed(page, name).getByTitle(/^Follow-up reminder:/)).toBeVisible();

  const note = `E2E note ${Date.now()}`;
  await details.getByLabel('New team note').fill(note);
  await details.getByRole('button', { name: 'Add note' }).click();
  await expect(details.locator('.notes').getByText(note)).toBeVisible();
  await expect(details.getByLabel('New team note')).toHaveValue('');
});

test('bulk select two chats and assign them', async ({ page, request }) => {
  await openInbox(page);
  const { agents } = await apiMeta(request);
  const assignee = agents[agents.length - 1];

  // Two chats on screen that are not already assigned to that agent.
  const candidates = (await apiList(request)).filter((c) => c.assignee !== assignee).slice(0, 2);
  expect(candidates).toHaveLength(2);
  const names = candidates.map(nameOf);
  for (const n of names) await rowNamed(page, n).getByRole('checkbox', { name: `Select ${n}`, exact: true }).check();

  const bar = page.getByRole('region', { name: 'Bulk actions' });
  await expect(bar).toContainText('2 selected');
  await bar.getByLabel('Assign selected chats to').selectOption(assignee);

  await expect(toast(page)).toContainText(`Assigned to ${assignee}: 2 chats`);
  await expect(bar).toHaveCount(0);
  for (const n of names) await expect(rowNamed(page, n).getByTitle(`Assigned to ${assignee}`)).toBeVisible();
  const after = await apiList(request);
  for (const c of candidates) expect(after.find((x) => x.id === c.id)?.assignee).toBe(assignee);
});

test('Overview shows the median reply time', async ({ page, request }) => {
  await openInbox(page);
  const overview = page.getByRole('region', { name: 'Overview' });
  const kpi = overview.locator('.kpi').filter({ hasText: 'Median reply time' });
  await expect(kpi).toBeVisible();
  await expect(kpi.locator('.kpi-value')).toHaveText(/^(\d+s|\d+m|\d+h \d+m|\d+d \d+h)$/);
  await expect(kpi).toContainText('Target: under 1h 0m');

  const stats = await (await request.get('/api/stats')).json();
  expect(stats.medianResponseSeconds).toBeGreaterThan(0);
});

test('deep link /app?c=<id> opens that chat', async ({ page, request }) => {
  const items = await apiList(request, { filter: 'ALL' });
  const target = items[items.length - 1]; // far down the list, so not opened by accident
  const name = nameOf(target);

  await page.goto(`/app?c=${target.id}`);
  await expect(threadHeading(page, name)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`[?&]c=${target.id}(&|$)`));
});

test('? opens the keyboard shortcuts help', async ({ page }) => {
  await openInbox(page);
  await blur(page);
  await page.keyboard.press('?');
  const dialog = page.getByRole('dialog', { name: 'Keyboard shortcuts' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Resolve conversation');
  await expect(dialog).toContainText('Insert a suggested saved reply');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
});
