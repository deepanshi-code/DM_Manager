# Testing and evaluation

What was tested, how, the results, and what is **not** yet evaluated. Every number below
can be reproduced with the commands shown. Last measured on 2 Dec 2026 on a Windows 11 laptop,
Node.js 24, embedded PostgreSQL (PGlite).

## 1. Summary

| Area | Method | Result |
|---|---|---|
| Server logic and API | 108 automated tests (`npm test`) | **108 / 108 pass** (2 embedding parity tests skip without the downloaded model) |
| Code coverage | Node's built-in coverage | **94.0 % of lines**, 87.2 % of branches, 89.6 % of functions |
| ML tools | 17 Python tests (`npm run test:ml`) | **17 / 17 pass** |
| Correctness under load | 5,498 webhook events, 1,500 customers (`npm run loadtest`) | **All 6 checks pass**: nothing lost, nothing duplicated |
| Speed under load | Same run | 100–180 webhook events/s across runs; inbox loads in under 30 ms with ~2,000 chats |
| Security | Signature, login, cross-site, injection, header and dependency checks | **No issues open**; fixed during testing (§5, §6) |
| Classifier robustness | Bootstrap intervals, calibration, ablation, 131-message challenge set, embedding baseline (§4) | Deployed model generalises poorly to new wording (39.2 % macro-F1); embedding model 63.0 % (int8 in Node 60.0 %, built behind a flag, not deployed: failed its memory and challenge gates, §4) |
| Classifier | Retrained from scratch (`python ml/train.py`) | **Reproducible**; complaint recall of the deployed policy raised from 21.6 % to 54.1 % (§4) |
| User interface | 24 automated browser tests in Microsoft Edge (`npm run test:e2e`): 9 flow tests and 15 accessibility/keyboard checks, plus a manual walkthrough | **24 / 24 pass** (§6b) |
| Accessibility | axe-core 4.14.1, WCAG 2.0/2.1 A and AA rules, 9 states incl. dark mode and phone width | **165 failing elements → 0**, no rules suppressed ([ACCESSIBILITY.md](ACCESSIBILITY.md)) |
| Privacy | Retention and erasure features with 7 tests (`privacy.test.js`) | Old resolved chats redacted without changing metrics; one customer erased completely (§5a) |
| AI-assisted code review | 6 AI review agents, each finding re-checked by 3 more AI agents (§6a) | **26 confirmed defects, all fixed** with regression tests |

## 2. Automated tests

```bash
npm test          # 108 server tests
npm run test:e2e  # 9 browser tests (Playwright + Microsoft Edge) (node:test, real PostgreSQL via PGlite)
npm run test:ml   # 17 Python tests for the anonymiser and agreement tools
```

| Suite | Tests | What it covers |
|---|---|---|
| `stateMachine.test.js` | lifecycle rules | allowed status changes, overdue and 24-hour window maths |
| `flow.test.js` | Phase 1–2 behaviour | idempotent webhooks, reply timer, ordering, intent and priority, Undo |
| `classifier.test.js` | model in Node | JS output matches Python probabilities (< 1e-4), rule fallbacks |
| `embedding.test.js` | optional embedding model | Node int8 embeddings, probabilities and decisions match Python (< 1e-3; skipped without `npm run model:fetch`), fallback to TF-IDF on missing/corrupt files, CLASSIFIER flag |
| `phase3.test.js` | saved replies | suggestions by type, usage and edit tracking, validation, team stats |
| `phase4.test.js` | Instagram + login | Send API request shape and errors, echoes (both arrival orders), username lookup, login, sessions, throttling |
| `workspace.test.js` | team features | notes, reminders (rules and auto-clear), order numbers, presence, Mine, bulk actions, report |
| `http.test.js` | real HTTP | webhook handshake and signatures, full agent flow, security checks, bad input, security headers |
| `demo.test.js` | hosted demo | demo inbox loaded and refreshed by age, interrupted loads redone, refusal to wipe in real-customer mode |
| `privacy.test.js` | privacy | retention off by default, only old resolved chats redacted, metrics unchanged, erasure of one customer only, dry run |
| `review-fixes.test.js` | review findings | late webhooks, first-reply times, echo attribution, CSV formula injection, login throttling |

**Coverage** (`node --test --experimental-test-coverage "test/**/*.test.js"` in `server/`):

| File | Lines |
|---|---|
| services/conversations.js | 99.4 % |
| services/workspace.js | 99.1 % |
| routes/api.js | 99.0 % |
| routes/webhook.js | 97.0 % |
| demo.js | 96.9 % |
| auth.js | 91.3 % (uncovered: password change and account enable/disable, used by the CLI) |
| services/privacy.js | 93.5 % |
| **all files** | **94.0 %** (startup code in index.js is tested by running it, not line by line) |

## 3. Load test: correct at high volume?

The problem statement is 500+ DMs a day. The test sends about 10 days of that volume, faster
than real life, including Meta's re-deliveries and replies typed on a phone.

```bash
npm run loadtest
```

| Correctness check | Result |
|---|---|
| Every unique DM stored exactly once | PASS (4,672 / 4,672) |
| Every phone reply (echo) stored once | PASS (828 / 828) |
| No message stored twice (≈10 % re-deliveries ignored) | PASS (0 duplicates) |
| One conversation per customer | PASS (1,951 / 1,951) |
| No unanswered chat hidden from "To reply" | PASS (0 hidden) |
| No webhook answered with an error | PASS (0) |

| Speed | Result |
|---|---|
| Steady load, 20 deliveries at a time | latest run: 5,498 events in 30.6 s ≈ **180 events/s**; latency p50 107 ms, p95 139 ms, p99 177 ms (an earlier run on the same laptop: 103 events/s, p95 227 ms) |
| Burst: 500 new DMs, 50 connections at a time | all stored in 2.6 s; p95 343 ms (earlier run: 4.6 s, p95 605 ms) |
| Extreme burst: 500 connections at the same instant | Windows refused 234 connections; after re-delivery (what Meta does) **all stored once** |
| Dashboard reads with ~2,000 chats / 5,500 messages | inbox 18 ms, search 10 ms, stats 17 ms, open a chat 5 ms (earlier run: 28 / 19 / 35 / 11 ms) |

**Reading these numbers:** speed varies between runs on a laptop (other programs, power mode), so
both runs are shown. 500 DMs a day averages one every ~3 minutes, so ~100 events per
second is far above the need, even for peaks. The extreme-burst result is a limit of one
laptop and one process, not of the design: nothing was lost, because unanswered webhooks are
re-delivered. For a much larger shop, the next steps are a hosted PostgreSQL and a queue
between the webhook and the database (see README → Known limitations).

## 4. Classifier: reproducible?

`python ml/generate_dataset.py` then `python ml/train.py` rebuilds the dataset and retrains the
model from scratch; the result is identical apart from its timestamp (checked twice).

The code review (§6a) found that the deployed policy let a low-confidence model override a
matching **complaint** keyword, so most complaints lost their URGENT priority. The policy now
checks the complaint rule first (same rule in Node and in `train.py`, so the report measures what
the server runs). Retrained results on the synthetic test set:

| Approach (synthetic test set, 380 rows) | Accuracy | Macro-F1 | Complaint recall |
|---|---|---|---|
| Keyword rules (leaked: written after seeing all templates) | 76.6 % | 79.0 % | 54.1 % |
| Server policy **before** the fix (model if confident → rules → model) | 76.1 % | 73.9 % | 21.6 % |
| Server policy **after** the fix (complaint keyword → model if confident → rules → model) | **79.2 %** | **78.1 %** | **54.1 %** |

These are **synthetic-data results**, useful for comparing approaches, not real-world
accuracy. The rule baseline and the rule features are optimistic because the rules were written
after seeing all templates. Complaint recall is still only about half, so complaints remain the
weakest class. Real-data evaluation is listed in §8.

**Cost-aware complaint threshold (2 Dec 2026).** A further policy step flags a message as a
complaint when the model's P(complaint) ≥ τ_c, even if another class scores higher. τ_c = 0.2 was
chosen on the training data only (grouped 5-fold cross-validation), minimising
5 × missed complaints + 1 × false alarms; the 5:1 cost ratio is an assumption, not a measurement.
**On the test set it changes no decisions**: all metrics above are identical. The 17 complaints
still missed come from two phrasings ("packaging was opened when it arrived", "paid 3 days ago,
no confirmation yet") whose P(complaint) is 0.08–0.11, no better than chance over 11 classes, so
no threshold can catch them without flooding agents with false alarms. Fixing them needs better
features or real data. Details: `ml/reports/phase2_evaluation.md`.

**Uncertainty, calibration and ablation** (`python ml/analysis.py` → `ml/reports/analysis.md`).
Template-bootstrap 95 % intervals are wide (policy macro-F1 78.1 % [67.1, 87.5]; complaint recall
54.1 % [10.5, 100]) because the test set has only 50 templates (5 for complaints), and the policy
cannot be told apart from the leaked keyword baseline. Calibration: ECE 0.303, Brier 0.454 (the
model is under-confident). Ablation in grouped CV: word n-grams alone 38.2 %, rule features alone
82.9 %, both 79.0 % macro-F1, so **the deployed model's synthetic scores come mostly from the leaked
rules**.

**Challenge set and semantic baseline** (`ml/data/challenge.csv`, 131 developer-written messages
with new phrasings, evaluation only; `python ml/embedding_baseline.py` →
`ml/reports/embedding_baseline.md`). On unseen phrasings the deployed policy drops to 39.2 %
macro-F1 and 22.2 % complaint recall. A multilingual sentence-embedding model
(paraphrase-multilingual-MiniLM-L12-v2 + logistic regression, settings chosen on train only)
reaches 63.0 % and 51.9 % with the same policy, while tying on the synthetic test set (78.2 %).
Agent corrections can be folded into training with `python ml/train.py --corrections <csv>`.

**Embedding classifier in the Node server: built, behind a flag, NOT deployed (8 Dec 2026).**
The server can now run the embedding model itself (`CLASSIFIER=embedding`; default and hosted demo:
`CLASSIFIER=tfidf`). It uses the int8 ONNX file published in the model's own Hugging Face repo
(`onnx/model_quint8_avx2.onnx`, 113 MB, pinned revision `e8f8c21`, SHA-256 checked by
`npm run model:fetch` and again at load), sentence-transformers' mean pooling + L2 normalisation, and a
logistic-regression head retrained on the int8 embeddings (`python ml/export_embedding.py` →
`server/src/classifier/embedding_head.json`, `ml/reports/embedding_deploy.md`). If the model cannot be
loaded the server logs why and falls back to TF-IDF. Two go/no-go gates were set in advance:

| Gate | Criterion | Measured | Verdict |
|---|---|---|---|
| A1 int8 fidelity | mean cosine(int8, PyTorch) ≥ 0.98 over train/test/challenge (1,468 texts) | mean 0.9927, min 0.9321 | pass |
| A2 test accuracy | policy + τ_c macro-F1 ≥ 78.2 − 2 = 76.2 % | 78.17 % | pass |
| A2 challenge accuracy | policy + τ_c macro-F1 ≥ 63.0 − 3 = 60.0 % | **59.96 %** (complaint recall 51.9 %, precision 82.4 %) | **fail** (by 0.04 points) |
| B memory | peak RSS ≤ 400 MB, server as on Render (`--max-old-space-size=192`, PGlite, demo seed) | after start 614 MB, after 500 DMs 601 MB, peak working set 1,041 MB | **fail** |

Gate B context (Windows laptop, working set ≈ RSS, so Linux numbers will differ somewhat): the same
server with TF-IDF measures 271 MB after start (peak 1,044 MB, from PGlite start-up, not the
classifier), so the embedding model adds ~340 MB. Classifier alone, in-process: RSS 54 → 486 MB after
loading (peak 572 MB), 401 MB after 500 messages; the JavaScript tokenizer for the 250k-token vocabulary
alone takes ~270 MB RSS and 157 MB of the 192 MB heap cap, leaving the server almost no heap.
Turning off onnxruntime's memory arena or graph optimisation changed nothing measurable. Latency:
classify() median 8.4 ms, p95 14.5 ms (TF-IDF 0.06 / 0.18 ms); webhook round trip median 21.3 ms,
p95 37.6 ms (TF-IDF 9.0 / 12.4 ms); cold start 13.5 s vs 10.0 s, of which model load 2.4–3.2 s.
Node ↔ Python parity on 60 texts: max |Δ| 5.5e-8 (embeddings) and 7.1e-8 (probabilities), 60/60
identical decisions. **Decision: not deployed** (`render.yaml` unchanged). Switching back is
`CLASSIFIER=tfidf` or leaving CLASSIFIER unset.

## 5. Security checks

| Check | How | Result |
|---|---|---|
| Fake webhooks | unsigned, wrong-signature and tampered bodies | rejected (401), nothing stored |
| Webhook verify token | wrong token | rejected (403) |
| Login required (AUTH=on) | API without a session | 401 everywhere except login |
| Acting as someone else | send `agent: "Rohan"` while signed in as Asha | ignored: the session decides |
| Password storage | inspect hash | salted scrypt, never plain text |
| Guessing passwords | 5 wrong attempts | 6th blocked for 15 minutes (429) |
| Cross-site form posts | non-JSON write | refused (415); cookie is `SameSite=Lax`, `HttpOnly` |
| Script in a message | `<script>` / `onerror` payload via webhook | stored as text, shown as text (React escapes it) |
| SQL injection via search | `' OR 1=1 --`, `; DROP TABLE` | treated as text, tables intact |
| Oversized requests | 200 KB body | refused (413) |
| Report privacy | report CSV | contains no message text or notes |
| Dependencies | `npm audit` | 0 known vulnerabilities |

**Fixed during this pass:**
1. **Security headers added** (`nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
   and `Cache-Control: no-store` on API responses, so customer messages aren't cached on shared
   computers). Now tested.
2. **Search treated `%` and `_` as wildcards**, so searching "%" matched every chat. They're now
   literal characters. Now tested.

## 5a. Privacy

See [docs/PRIVACY.md](PRIVACY.md): what personal data is stored and why, `RETENTION_DAYS`
(redacts message text of resolved chats older than N days while keeping timestamps, so reply-time
metrics are unchanged; off by default), `npm run erase -- <id|@handle> [--dry-run]` (deletes one
customer's data in one transaction; the audit log keeps counts, not identifiers), and the relation
to India's DPDP Act 2023 in general terms (not legal advice). Existing tools compared in
[docs/COMPARISON.md](COMPARISON.md).

## 6. End-to-end walkthrough (browser)

Done by hand in the real dashboard, in demo mode. Login on/off is also covered by the
automated tests and was checked in the browser earlier.

| Flow | Result |
|---|---|
| Front page → Open dashboard → `/app`; logo back to `/` | works |
| Overview numbers; click "Overdue" card → overdue list | works |
| `j` opens next chat → `1` inserts saved reply with `[price]` selected → type → Ctrl+Enter | sent, recorded as saved reply, next chat opens |
| `e` resolves → Undo | chat returns to "To reply" with its timer |
| Correct a message type | header and priority update; correction stored |
| Search, type filter | correct rows |
| New DMs from the simulator | appear within one refresh (≤ 3 s) |
| Details panel: reminder, note, order numbers, activity | works (also at phone width) |
| Second agent opens same chat | "Rohan is also here" warning |
| Bulk assign 2 chats | both assigned, confirmation shown |
| Light / dark / phone width | no horizontal scroll, nothing cut off |

**Bug found and fixed:** when a customer's 24-hour reply window had closed, pressing `1` still
put a saved reply into the locked reply box. The key now does nothing in that case.

**Observed, not a bug:** a few `502` responses in the browser console. They most likely came
from the API restarting on its own after a code change; the dashboard recovered at the next
refresh. They aren't reproducible now, so the exact timing isn't proven.

## 6a. AI-assisted code review (before submission)

Six AI review agents each checked one area (server logic, dashboard, security, deployment, ML pipeline,
documentation). Every reported defect was then given to **three further AI agents** told to
disprove it; only defects at least two of them confirmed were kept, and each was verified by the
developer before fixing. The reviewers were AI agents, not independent human experts. 26 were confirmed (5 more were
refuted and dropped). All 26 are fixed, most with a regression test (`review-fixes.test.js`,
`demo.test.js`, Python tests).

| Severity | Defect (fixed) |
|---|---|
| High | Demo mode could wipe real data: `DEMO_SEED` together with real-customer settings would delete all chats after a quiet restart. The server now refuses to start with that combination. |
| High | Complaints lost URGENT priority when a low-confidence model overrode a complaint keyword (§4). |
| High | The hosted demo could stay stale (closed reply windows) if anyone had replied recently; freshness is now measured from when the demo was loaded, with an hourly check. |
| High | If the server was unreachable on first load, the dashboard silently assumed no login was needed and never showed the login screen; it now shows "Connecting…" and retries. |
| Medium | A late or retried customer message that had already been answered reopened the chat and restarted its timer. |
| Medium | A chat started by the business recorded a "first reply" before any customer message, giving negative first-reply times in the report. |
| Medium | Login throttling could be bypassed with parallel guesses, and its memory could be filled with huge random names. |
| Medium | CSV exports could run spreadsheet formulas written by a customer (`=HYPERLINK(...)`). |
| Medium | Keyword rules matched differently in Python and Node on Hindi, accented and trailing-newline text. |
| Medium | The anonymiser missed phone numbers in 3-3-4 groupings and UPI IDs with less common bank handles. |
| Medium | Dashboard: bulk actions could include chats that had left the list; switching chats during a send could clear the new chat's draft; a slow response could leave "Loading…" showing; errors were invisible on phones. |
| Medium | `train.py --real` measured the threshold-only model, not the policy the server runs. |
| Low | Eight smaller issues: echo attribution in the activity log, Escape and `?` in dialogs, shortcuts after ticking a checkbox, sign-out leftovers, unhandled Undo errors, interrupted demo loads, lowercase or all-caps names in the anonymiser, a wrong feature description in the ML report. |

## 6b. Automated browser tests

`npm run test:e2e` (Playwright, using the installed Microsoft Edge) builds the dashboard, starts a
fresh server on a throwaway database with the synthetic demo inbox, and checks nine flows: inbox
order (overdue first, matching the API), inserting and editing a saved reply and sending it,
resolve and Undo, correcting a message-type label, setting a reminder and adding a team note, bulk
assignment, the median reply time on Overview, a `/app?c=<id>` deep link, and the `?` shortcuts
help. **9 / 9 passed on three consecutive runs.** The same command also runs the accessibility
audit and keyboard checks in `e2e/accessibility.spec.mjs` (24 tests in total, all passing), including skip links and one Tab stop per inbox row.

## 7. How to repeat everything

```bash
npm test
npm run test:ml
npm run test:e2e
npm run loadtest
python ml/generate_dataset.py
python ml/train.py
npm audit
```

## 8. Not yet evaluated (be honest about these in the report)

| Gap | Why it matters | How to close it |
|---|---|---|
| **Problem not validated beyond one seller** | The need was described by one business | Run the survey and interviews in [docs/validation](validation/README.md) (also as a hosted form); evidence thresholds are fixed there in advance |
| **No real Instagram test yet** | The Meta API is tested against fakes that follow its documented format, not against Meta itself | Follow `docs/INSTAGRAM_SETUP.md` with a test account; record the result |
| **No real-message accuracy** | Synthetic data is cleaner than real DMs | Collect consented, anonymised messages (`ml/anonymize.py`), label them with two people (`ml/agreement.py`), run `train.py --real` |
| **No pilot with a shop** | The real question is whether customers get answered faster | One week before / one week after with one seller: median reply time, % on time, customers never answered, saved-reply use (all in the report CSV) |
| **No usability study** | Speed for real agents isn't measured | 3–5 people do fixed tasks; time them and use the SUS questionnaire. A ready kit (script, tasks, SUS form, scorer) is in [docs/usability](usability/README.md) |
| **No screen-reader test** | The automated audit (0 violations) covers only machine-checkable rules | A person tests the main flows with NVDA or Narrator ([ACCESSIBILITY.md](ACCESSIBILITY.md)) |
| **One server process** | Login throttling and "also viewing" live in memory | Move them to the database or Redis before running several servers |
