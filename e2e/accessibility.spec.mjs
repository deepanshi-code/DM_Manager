// Automated accessibility audit (axe-core) of the front page and the dashboard.
// Runs the WCAG 2.0/2.1 level A and AA rules on each screen state, in light and dark colour
// schemes and at phone width, and fails on any violation. Each run also writes the raw results
// to .e2e-data/a11y/<state>.json (summarise with: node e2e/a11y-summary.mjs).
// Only part of WCAG can be checked automatically; see docs/ACCESSIBILITY.md for what this misses.
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
const outDir = path.join(fileURLToPath(new URL('..', import.meta.url)), '.e2e-data', 'a11y');

const conversations = (page) => page.getByRole('region', { name: 'Conversations' });
const rows = (page) => conversations(page).locator('ul.rows > li');

async function openInbox(page) {
  await page.goto('/app');
  await expect(rows(page).first()).toBeVisible();
  // Overview numbers are loaded too, so the audit sees the finished screen, not a skeleton.
  await expect(page.locator('.kpi').first()).toBeVisible();
}

async function openConversation(page) {
  await openInbox(page);
  const row = rows(page).first();
  const name = (await row.locator('.row-name').innerText()).trim();
  await row.locator('button.row').click();
  await expect(page.getByRole('region', { name: `Conversation with ${name}`, exact: true })).toBeVisible();
  const details = page.getByRole('complementary', { name: 'Conversation details' });
  if (!(await details.isVisible())) await page.getByRole('button', { name: /details/i }).first().click();
  await expect(details).toBeVisible();
}

/** Run axe on the page (or one part of it), save the results, and expect no violations. */
async function audit(page, state, include) {
  // Let entrance transitions finish so colours are measured at their final values.
  await page.waitForTimeout(400);
  let builder = new AxeBuilder({ page }).withTags(TAGS);
  if (include) builder = builder.include(include);
  const results = await builder.analyze();
  mkdirSync(outDir, { recursive: true });
  writeFileSync(path.join(outDir, `${state}.json`), JSON.stringify({
    state,
    axeVersion: results.testEngine?.version,
    url: results.url,
    violations: results.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary })),
    })),
    // "Needs review": axe could not decide (e.g. text over a gradient). Checked by hand, see docs.
    incomplete: results.incomplete.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target.join(' ')) })),
  }, null, 2));
  const readable = results.violations.map((v) => `${v.id} [${v.impact}] x${v.nodes.length}: ${v.help}\n    ${v.nodes.slice(0, 5).map((n) => n.target.join(' ')).join('\n    ')}`);
  expect(readable, `axe violations in "${state}"`).toEqual([]);
}

test.describe('accessibility (light, desktop)', () => {
  test('front page', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    await audit(page, 'front-page');
  });

  test('inbox', async ({ page }) => {
    await openInbox(page);
    await audit(page, 'inbox');
  });

  test('open conversation with details panel', async ({ page }) => {
    await openConversation(page);
    await audit(page, 'conversation');
  });

  test('Overview screen', async ({ page }) => {
    await openInbox(page);
    const overview = page.getByRole('region', { name: 'Overview' });
    await expect(overview).toBeVisible();
    await audit(page, 'overview', '.main');
  });

  test('keyboard shortcuts dialog', async ({ page }) => {
    await openInbox(page);
    await page.evaluate(() => document.activeElement?.blur());
    await page.keyboard.press('?');
    await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeVisible();
    await audit(page, 'shortcuts-dialog');
  });

  test('saved replies manager', async ({ page }) => {
    await openInbox(page);
    await page.getByRole('button', { name: 'Saved replies' }).click();
    await expect(page.getByRole('dialog', { name: /saved replies/i })).toBeVisible();
    await audit(page, 'saved-replies');
  });
});

// Keyboard checks axe cannot make: focus is visible, dialogs keep and return focus,
// and the inbox can be worked without a mouse.
test.describe('keyboard', () => {
  /** Where focus is now: whether it is in a dialog, and whether a focus indicator is drawn. */
  const focusInfo = (page) => page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return null;
    const s = getComputedStyle(el);
    const ring = s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
    // Text boxes draw the ring on their wrapper (.search, .composer-box) via :focus-within.
    const wrapper = el.parentElement && getComputedStyle(el.parentElement).boxShadow !== 'none';
    return {
      name: el.getAttribute('aria-label') || el.textContent.trim().slice(0, 40) || el.tagName,
      inDialog: Boolean(el.closest('[role="dialog"]')),
      visible: ring || wrapper,
    };
  });

  test('every Tab stop on the inbox shows a focus indicator', async ({ page }) => {
    await openInbox(page);
    await page.mouse.move(0, 0);
    for (let i = 0; i < 30; i += 1) {
      await page.keyboard.press('Tab');
      const f = await focusInfo(page);
      expect(f, `Tab stop ${i + 1}`).not.toBeNull();
      expect(f.visible, `focus indicator on Tab stop ${i + 1} (${f.name})`).toBe(true);
    }
  });

  for (const [button, dialogName, presses] of [['Keyboard shortcuts', 'Keyboard shortcuts', 5], ['Saved replies', 'Saved replies', 60]]) {
    test(`${dialogName} dialog keeps focus inside and returns it on Escape`, async ({ page }) => {
      await openInbox(page);
      const opener = page.getByRole('button', { name: button });
      await opener.focus();
      await page.keyboard.press('Enter');
      await expect(page.getByRole('dialog', { name: dialogName })).toBeVisible();
      await expect.poll(async () => (await focusInfo(page))?.inDialog).toBe(true);
      for (let i = 0; i < presses; i += 1) {
        await page.keyboard.press(i % 3 === 2 ? 'Shift+Tab' : 'Tab');
        const f = await focusInfo(page);
        expect(f?.inDialog, `focus after key ${i + 1}`).toBe(true);
        expect(f.visible, `focus indicator on ${f.name}`).toBe(true);
      }
      await page.keyboard.press('Escape');
      await expect(page.getByRole('dialog')).toHaveCount(0);
      await expect(opener).toBeFocused();
    });
  }

  test('j opens the next chat and Escape goes back, without a mouse', async ({ page }) => {
    await openInbox(page);
    await page.evaluate(() => document.activeElement?.blur());
    await page.keyboard.press('j');
    await expect(page.getByRole('region', { name: /^Conversation with / })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('region', { name: 'Overview' })).toBeVisible();
  });

  test('skip links are the first Tab stops and move focus to the list and the conversation', async ({ page }) => {
    await openInbox(page);
    await page.mouse.move(0, 0);
    await page.keyboard.press('Tab');
    const toList = page.getByRole('link', { name: 'Skip to conversation list', exact: true });
    await expect(toList).toBeFocused();
    await expect(toList).toBeInViewport();
    await page.keyboard.press('Enter');
    await expect(rows(page).first().locator('button.row')).toBeFocused();

    // Open a chat with the keyboard, then jump from the top of the page straight to it.
    await page.keyboard.press('Enter');
    await expect(page.getByRole('region', { name: /^Conversation with / })).toBeVisible();
    // (After blur() browsers resume Tab from the last focused element, so start at the first link.)
    await toList.focus();
    await page.keyboard.press('Tab');
    const toMain = page.getByRole('link', { name: 'Skip to conversation', exact: true });
    await expect(toMain).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.locator('#main-content')).toBeFocused();
    await page.keyboard.press('Tab');
    const inMain = await page.evaluate(() => Boolean(document.activeElement?.closest('#main-content')));
    expect(inMain, 'the next Tab stop is inside the conversation').toBe(true);
  });

  test('each inbox row is one Tab stop until a bulk selection starts', async ({ page }) => {
    await openInbox(page);
    await rows(page).first().locator('button.row').focus();
    await page.keyboard.press('Tab');
    await expect(rows(page).nth(1).locator('button.row')).toBeFocused();

    // Starting a selection (x on the open chat) brings the checkboxes into the Tab order.
    await rows(page).first().locator('button.row').click();
    await page.evaluate(() => document.activeElement?.blur());
    await page.keyboard.press('x');
    await expect(page.getByText(/1 selected/)).toBeVisible();
    await rows(page).nth(1).locator('button.row').focus();
    await page.keyboard.press('Shift+Tab');
    await expect(rows(page).nth(1).getByRole('checkbox')).toBeFocused();
  });
});

test.describe('accessibility (phone width)', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('inbox at 390x844', async ({ page }) => {
    await page.goto('/app');
    await expect(rows(page).first()).toBeVisible();
    await audit(page, 'inbox-phone');
  });
});

test.describe('accessibility (dark colour scheme)', () => {
  test.use({ colorScheme: 'dark' });

  test('inbox (dark)', async ({ page }) => {
    await openInbox(page);
    await audit(page, 'inbox-dark');
  });

  test('open conversation with details panel (dark)', async ({ page }) => {
    await openConversation(page);
    await audit(page, 'conversation-dark');
  });
});
