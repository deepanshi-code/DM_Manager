# Accessibility audit

An automated WCAG 2.1 A/AA audit of the front page and the dashboard, the fixes it led to,
and what automated checks cannot tell us.

## Method

- **Tool:** [axe-core](https://github.com/dequelabs/axe-core) 4.14.1 through `@axe-core/playwright` 4.14.1,
  inside the existing Playwright e2e suite (Microsoft Edge, `channel: 'msedge'`, server on port 4310
  with the synthetic demo inbox, see `e2e/start-server.mjs`).
- **Rules:** axe rules tagged `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` (WCAG 2.0 and 2.1, levels A and AA).
  Best-practice rules (e.g. `heading-order`, `region`) are not part of the pass/fail gate; a one-off
  best-practice run on the inbox found no violations.
- **Spec:** `e2e/accessibility.spec.mjs`. Every state must have **zero violations**; there are no
  rule suppressions and no excluded elements. Raw results per state are written to
  `.e2e-data/a11y/<state>.json`; `node e2e/a11y-summary.mjs` prints them by rule and impact.
- **States audited** (whole page unless noted):

| State | How it is reached | Viewport / scheme |
|---|---|---|
| `front-page` | `/` | 1440x900, light |
| `inbox` | `/app`, list and Overview loaded | 1440x900, light |
| `conversation` | first chat opened, details panel open | 1440x900, light |
| `overview` | `/app`, audit limited to `.main` (the Overview screen) | 1440x900, light |
| `shortcuts-dialog` | `?` pressed on the inbox | 1440x900, light |
| `saved-replies` | ⚡ Saved replies button | 1440x900, light |
| `inbox-phone` | `/app` | 390x844, light |
| `inbox-dark` | `/app` | 1440x900, `colorScheme: 'dark'` |
| `conversation-dark` | first chat + details panel | 1440x900, `colorScheme: 'dark'` |

Not audited: the login screen (the e2e server runs with `AUTH=off`), the front page in dark mode,
the conversation and dialogs at phone width, and transient states (toasts, bulk-action bar,
account menu, error banners).

## Baseline (before fixes)

Recorded with the spec above against the unchanged client. Saved as
`docs/accessibility-baseline.json` (rule, impact, node count and selectors per state).
Counts are failing **elements** (axe "nodes"); the same element is counted again in every state where
it is on screen (e.g. the rail badge appears in six states).

| State | `color-contrast` (serious) | `label-content-name-mismatch` (serious) | Total |
|---|---:|---:|---:|
| front-page | 6 | 0 | 6 |
| inbox | 17 | 11 | 28 |
| conversation | 11 | 2 | 13 |
| overview | 11 | 9 | 20 |
| shortcuts-dialog | 17 | 11 | 28 |
| saved-replies | 20 | 11 | 31 |
| inbox-phone | 5 | 0 | 5 |
| inbox-dark | 12 | 11 | 23 |
| conversation-dark | 9 | 2 | 11 |
| **All states** | **108** | **57** | **165** |

Only two rules failed, all at impact *serious*; no critical, moderate or minor violations.
The 165 element failures come from seven root causes:

| Root cause | Rule | Measured |
|---|---|---|
| `--faint` text colour (timestamps, day separators, panel hints, table headers, "used n times", landing preview) | color-contrast | 3.23:1 on white, 2.96:1 on `--bg` (light); 4.05:1 / 4.3:1 (dark) |
| Avatar initials (`hsl(h 40% 36%)` on `hsl(h 55% 93%)`) | color-contrast | 4.14–4.25:1 for yellow/green/teal hues (worst hue: 3.78:1) |
| Faded avatar behind the row checkbox on hover (`opacity: .25`) | color-contrast | 1.47:1 (light), 1.66:1 (dark) |
| Rail badge: white on `#e5484d` (overdue) / `#3b74f5` | color-contrast | 3.91:1 / 4.20:1 |
| Rail Inbox button: name "Inbox", visible text is the badge count | label-content-name-mismatch | — |
| Rail account button: name "Asha: account menu", visible text is the initials "AS" | label-content-name-mismatch | — |
| Overview "waiting by message type" bars: `aria-label` "Price: 5 waiting. Show these chats." while the visible text is "Price 5" | label-content-name-mismatch | — |

## Fixes

All in `client/src`; no change to `server/` or `ml/`.

| File | Change |
|---|---|
| `styles.css` | `--faint` light `#8a8f9c` → `#686d7b` (4.5:1 on `--bg` and `--accent-soft`, 5:1 on white); dark `#737885` → `#8a8f9c` (5.5:1 on `--surface`, 4.7:1 on `--accent-soft`). Same token is used by `landing.css`, which fixes the front page too. |
| `styles.css` | Avatar initials `hsl(h 40% 36%)` → `hsl(h 40% 32%)`: at least 4.6:1 for every hue 0–359 (checked numerically). |
| `styles.css` + `components/Avatar.jsx` | Initials wrapped in `.avatar-initials`; while the row checkbox is shown (hover / selecting) the initials are `visibility: hidden` and the faded circle stays. The name is printed next to the avatar, so nothing is lost. |
| `styles.css` | Rail badge `#3b74f5` → `#2f6be8` and overdue `#e5484d` → `#d4343b` (both 4.8:1 with white). |
| `styles.css` | `.kbd-on-primary` (the `j` key chip on the blue "start" button): darker chip in light mode, 3.8:1 → 6.6:1. axe listed this as *needs review* (text too short to judge), the ratio was computed by hand. |
| `components/Rail.jsx` | Rail button name includes the visible badge: "Inbox, 26 waiting". Account button: "Account menu: Asha, initials AS". |
| `components/Overview.jsx` | Bar buttons take their name from the visible text plus screen-reader-only context ("Price 5 waiting. Show these chats."); the decorative bar track is `aria-hidden`. |
| `components/trapFocus.js` (new), `ShortcutsHelp.jsx`, `SavedReplies.jsx` | Tab / Shift+Tab stay inside the modal dialogs. Before, one Tab from the shortcuts dialog's Close button moved focus to the page behind the dialog (found by the keyboard check below, not by axe). |

Visual design is unchanged apart from slightly darker secondary text, slightly darker avatar initials
and badges, and a darker key chip on the primary button.

## Result after fixes

`e2e/accessibility.spec.mjs`: **0 violations in all 9 states** (light, dark, phone width), with no
exclusions and no disabled rules. With the fixes in place, two consecutive full `npm run test:e2e` runs
passed 22/22 (13 accessibility/keyboard tests + 9 existing dashboard tests), and `npm test` passed
101/101. (An earlier full run had 3 failures with `net::ERR_NETWORK_IO_SUSPENDED` and test times far
beyond the 30 s timeout, which points to the machine suspending mid-run; it was not counted.)

axe also reports *needs review* items (it could not decide). On the inbox these were five
colour-contrast checks, all verified by hand from computed colours:

| Element | Why axe could not decide | Measured |
|---|---|---|
| Count in the active view tab | pseudo-element background | 5.5:1 light, 6.8:1 dark |
| "More" view select | gradient (the arrow) as background | `--muted` on white: 6.1:1 |
| `j` chip on the primary button | text too short | 6.6:1 after the fix (was 3.8:1) |
| Reply-rate ring label (two elements) | SVG under the text | 6.1:1 or more |

## Keyboard checks (Playwright, in the same spec)

- **Focus visible:** the first 30 Tab stops on the inbox (rail, view tabs, filters, search, rows and
  their checkboxes) each draw a focus ring (outline, or the wrapper's ring for text boxes).
- **Dialogs:** the shortcuts dialog and the saved-replies manager are opened from their rail buttons with
  Enter; focus moves into the dialog, stays there for 5 / 60 mixed Tab and Shift+Tab presses with a
  visible ring, and Escape closes the dialog and returns focus to the button that opened it.
- **Working without a mouse:** `j` opens the next chat, Escape returns to the Overview.

- **One Tab stop per inbox row:** the row's select checkbox joins the Tab order only once a bulk
  selection has started (`x` on the open chat starts one); before that, Tab moves row to row.
- **Skip links:** the first two Tab stops are "Skip to conversation list" (focuses the first row,
  past the search and filter boxes) and "Skip to conversation" ("Skip to main content" when no chat is
  open), which focuses the main area so the next Tab is inside the conversation. They are hidden until
  focused. Both behaviours are checked by tests in `e2e/accessibility.spec.mjs`.

Earlier each row took two Tab stops and there was no skip link, so reaching the conversation by Tab
alone took many presses; both were fixed after the first audit.

## What this audit does not cover

Automated rules can only test what is machine-decidable, so only a portion of WCAG is covered:
many success criteria (e.g. 1.3.3, 2.4.6, 3.3.3) need human judgement. Treat the zero-violation result
as "no machine-detectable failures in these states", not as "WCAG 2.1 AA conformant". In particular,
not covered here:

- **Screen-reader experience:** whether announcements make sense in order, whether polling updates
  (the live summary line, toasts) are too chatty, how the conversation list and message thread read in
  NVDA, JAWS, VoiceOver and TalkBack. Needs testing with real screen readers.
- **Cognitive load and plain language:** whether labels, message-type names and the Overview are
  understandable, and whether auto-advance after sending is predictable (WCAG 3.2, 3.3).
- **Meaningful alt text and names:** axe checks that a name exists and contains the visible label, not
  that it is accurate.
- **Reflow and zoom** at 200 %/400 % (1.4.4, 1.4.10), **text spacing** (1.4.12), **content on
  hover/focus** for the rail tooltips (1.4.13), **timing** of toasts with Undo (2.2.1).
- **States not audited** (see Method), and colour in the message-type and priority pills that is
  only checked for contrast, not for whether colour alone carries meaning (1.4.1).
- **Real users:** none of this replaces testing with disabled users.
