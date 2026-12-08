import { before, test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { classify, decide, initClassifier, predictProba, modelInfo } from '../src/classifier/index.js';
import { keywordIntent, preprocess, tokens } from '../src/classifier/features.js';
import { conversationIntent, isChasing, priorityFor } from '../src/intents.js';

const parity = JSON.parse(readFileSync(new URL('./fixtures/classifier_parity.json', import.meta.url), 'utf8'));

// These tests are about the TF-IDF model, whatever CLASSIFIER the shell has set (embedding: embedding.test.js).
before(() => initClassifier({ kind: 'tfidf' }));

test('model loads (default backend: TF-IDF)', () => {
  const info = modelInfo();
  assert.equal(info.available, true, info.error);
  assert.equal(info.backend, 'tfidf');
  assert.deepEqual(info.classes, parity.classes);
});

test('JS inference matches the Python model (parity)', () => {
  let worst = 0;
  for (const sample of parity.samples) {
    const { proba } = predictProba(sample.text);
    proba.forEach((p, k) => {
      worst = Math.max(worst, Math.abs(p - sample.proba[k]));
    });
    const argmax = (arr) => arr.indexOf(Math.max(...arr));
    assert.equal(argmax(proba), argmax(sample.proba), `different top class for "${sample.text}"`);
  }
  assert.ok(worst < 1e-4, `max probability difference ${worst}`);
});

test('model.json carries the complaint cut-off tau_c chosen in ml/train.py', () => {
  const info = modelInfo();
  assert.equal(info.complaintThreshold, parity.complaint_threshold);
  assert.equal(info.threshold, parity.threshold);
});

test('classify() matches Python policy_decide on real messages (parity)', async () => {
  const kc = parity.classes.indexOf('complaint');
  let checked = 0;
  for (const sample of parity.samples) {
    // Skip a sample only if a probability sits within the 1e-4 parity tolerance of a cut-off,
    // where rounding could legitimately flip the decision.
    const near = (p, t) => t != null && Math.abs(p - t) < 1e-4;
    if (near(Math.max(...sample.proba), parity.threshold) || near(sample.proba[kc], parity.complaint_threshold)) continue;
    const r = await classify(sample.text);
    assert.deepEqual(
      { intent: r.intent, source: r.source, lowConfidence: r.lowConfidence },
      sample.policy,
      `different decision for "${sample.text}"`,
    );
    checked++;
  }
  assert.ok(checked >= parity.samples.length - 2, `only ${checked} samples checked`);
});

test('decide() matches Python policy_decide on constructed cases, incl. the tau_c step', () => {
  assert.ok(parity.policy_cases.length > 0);
  let tauCases = 0;
  for (const c of parity.policy_cases) {
    const r = decide(c.proba, parity.classes, c.rule, parity.threshold, parity.complaint_threshold);
    assert.deepEqual({ intent: r.intent, source: r.source, lowConfidence: r.lowConfidence }, c.expected,
      `proba ${JSON.stringify(c.proba)} rule ${c.rule}`);
    if (c.expected.intent === 'complaint' && c.expected.source === 'model'
      && c.proba.indexOf(Math.max(...c.proba)) !== parity.classes.indexOf('complaint')) tauCases++;
  }
  if (parity.complaint_threshold != null) assert.ok(tauCases > 0, 'no case exercises the tau_c step');
});

test('tau_c step: complaint wins below the top class, and is off when tau_c is null', () => {
  const classes = parity.classes;
  const proba = classes.map((c) => (c === 'complaint' ? 0.25 : c === 'price' ? 0.55 : 0.2 / (classes.length - 2)));
  assert.deepEqual(decide(proba, classes, null, 0.3, 0.2),
    { intent: 'complaint', confidence: 0.25, source: 'model', lowConfidence: true });
  assert.equal(decide(proba, classes, null, 0.3, 0.3).intent, 'price');
  assert.equal(decide(proba, classes, null, 0.3, null).intent, 'price');
  assert.equal(decide(proba, classes, 'size', 0.3, 0.2).intent, 'complaint');
});

test('preprocessing normalises numbers, repeats and case', () => {
  assert.equal(preprocess('PRICE???? Order 12345'), 'price?? order 0');
  assert.deepEqual(tokens('hiiiii, kitna ka hai?'), ['hii', 'kitna', 'ka', 'hai', '?']);
  assert.deepEqual(tokens('😍😍'), []);
});

test('keyword rules: first matching rule wins', () => {
  assert.equal(keywordIntent('received a damaged order'), 'complaint'); // complaint beats order
  assert.equal(keywordIntent('COD available?'), 'cod_shipping');
  assert.equal(keywordIntent('qwerty'), null);
});

test('classify always returns a label with its source', async () => {
  for (const text of ['price?', 'order 12345 kab aayega', 'asdfgh', '']) {
    const r = await classify(text);
    assert.ok(typeof r.intent === 'string' && r.intent.length > 0);
    assert.ok(['model', 'rules', 'none'].includes(r.source));
    assert.equal(typeof r.lowConfidence, 'boolean');
  }
  assert.equal((await classify('price?')).intent, 'price');
});

test('an unanswered complaint stays the conversation topic', () => {
  const unanswered = [{ intent: 'complaint' }, { intent: 'price' }];
  assert.equal(conversationIntent([...unanswered].reverse(), unanswered), 'complaint');
  assert.equal(conversationIntent([{ intent: 'follow_up' }, { intent: 'size' }], []), 'size');
  assert.equal(conversationIntent([{ intent: 'greeting' }], []), 'greeting');
  assert.equal(conversationIntent([], []), null);
});

test('chasing = a nudge after an earlier unanswered message', () => {
  assert.equal(isChasing([{ intent: 'price' }, { intent: 'follow_up' }]), true);
  assert.equal(isChasing([{ intent: 'price' }, { intent: 'greeting' }]), true);
  assert.equal(isChasing([{ intent: 'follow_up' }]), false);
  assert.equal(isChasing([{ intent: 'price' }, { intent: 'size' }]), false);
});

test('priority', () => {
  assert.equal(priorityFor('complaint', false), 'URGENT');
  assert.equal(priorityFor('price', true), 'URGENT');
  assert.equal(priorityFor('spam', false), 'LOW');
  assert.equal(priorityFor('price', false), 'NORMAL');
});
