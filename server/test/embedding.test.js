// Embedding classifier (CLASSIFIER=embedding): Node <-> Python parity, the flag, and the fallback to TF-IDF.
// The parity tests need the model files (~120 MB, not in git): run `npm run model:fetch` first.
// Without them they are SKIPPED with a message, so CI without the model still passes.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { config } from '../src/config.js';
import { classify, classifyTfidf, initClassifier, modelInfo } from '../src/classifier/index.js';
import { HEAD, MODEL_FILES, headProba, meanPoolNormalise } from '../src/classifier/embedding.js';

const fixture = JSON.parse(readFileSync(new URL('./fixtures/embedding_parity.json', import.meta.url), 'utf8'));
const modelDir = config.classifierModelDir;
const missing = Object.keys(MODEL_FILES).filter((f) => !existsSync(path.join(modelDir, f)));
const SKIP = missing.length
  ? `embedding model files not found in ${modelDir} (${missing.join(', ')}); run \`npm run model:fetch\` to enable this test`
  : false;
const TOL = 1e-3;

test('head and parity fixture come from the same export', () => {
  assert.deepEqual(fixture.classes, HEAD.classes);
  assert.equal(fixture.threshold, HEAD.threshold);
  assert.equal(fixture.complaint_threshold, HEAD.complaint_threshold);
  assert.equal(fixture.model.sha256, MODEL_FILES[HEAD.model.onnx_file].sha256);
  assert.equal(HEAD.coef.length, HEAD.classes.length);
  assert.ok(HEAD.coef.every((row) => row.length === HEAD.model.dim));
  assert.ok(fixture.samples.length >= 50);
});

test('mean pooling ignores padding and normalises to unit length', () => {
  // 3 tokens x 2 dims, last token is padding.
  const e = meanPoolNormalise(new Float32Array([1, 0, 3, 4, 100, 100]), [1, 1, 0], 3, 2);
  // mean of (1,0),(3,4) = (2,2) -> (0.7071, 0.7071)
  assert.ok(Math.abs(e[0] - Math.SQRT1_2) < 1e-9 && Math.abs(e[1] - Math.SQRT1_2) < 1e-9);
  const p = headProba(new Float64Array(HEAD.model.dim));
  assert.ok(Math.abs(p.reduce((a, b) => a + b, 0) - 1) < 1e-12);
});

test('Node int8 embeddings + head match Python (parity)', { skip: SKIP }, async (t) => {
  const { loadEmbeddingModel } = await import('../src/classifier/embedding.js');
  const m = await loadEmbeddingModel(modelDir);
  let worstEmb = 0;
  let worstP = 0;
  for (const s of fixture.samples) {
    const { proba, embedding } = await m.proba(s.text);
    s.emb8.forEach((v, d) => { worstEmb = Math.max(worstEmb, Math.abs(embedding[d] - v)); });
    s.proba.forEach((v, k) => { worstP = Math.max(worstP, Math.abs(proba[k] - v)); });
  }
  t.diagnostic(`max |Δ| first 8 embedding dims ${worstEmb.toExponential(2)}, probabilities ${worstP.toExponential(2)}`);
  assert.ok(worstEmb < TOL, `max embedding difference ${worstEmb}`);
  assert.ok(worstP < TOL, `max probability difference ${worstP}`);
});

test('classify() with CLASSIFIER=embedding matches Python policy_decide (parity)', { skip: SKIP }, async (t) => {
  const info = await initClassifier({ kind: 'embedding', modelDir });
  assert.equal(info.backend, 'embedding', info.fallback);
  assert.equal(info.threshold, fixture.threshold);
  assert.equal(info.complaintThreshold, fixture.complaint_threshold);
  const kc = fixture.classes.indexOf('complaint');
  const near = (p, t) => t != null && Math.abs(p - t) < TOL;
  let checked = 0;
  for (const s of fixture.samples) {
    // Within the parity tolerance of a cut-off, rounding could legitimately flip the decision.
    if (near(Math.max(...s.proba), fixture.threshold) || near(s.proba[kc], fixture.complaint_threshold)) continue;
    const r = await classify(s.text);
    assert.deepEqual({ intent: r.intent, source: r.source, lowConfidence: r.lowConfidence }, s.policy,
      `different decision for ${JSON.stringify(s.text)}`);
    checked++;
  }
  t.diagnostic(`${checked} of ${fixture.samples.length} decisions compared, all identical`);
  assert.ok(checked >= fixture.samples.length - 3, `only ${checked} of ${fixture.samples.length} samples checked`);
});

test('CLASSIFIER=embedding without model files falls back to TF-IDF (server still starts)', async () => {
  const empty = mkdtempSync(path.join(os.tmpdir(), 'dm-no-model-'));
  try {
    const info = await initClassifier({ kind: 'embedding', modelDir: empty });
    assert.equal(info.backend, 'tfidf');
    assert.equal(info.requested, 'embedding');
    assert.match(info.fallback, /missing.*model:fetch/);
    assert.equal(info.available, true);
    for (const text of ['price?', 'parcel aaya hi nahi, bahut bura', '']) {
      assert.deepEqual(await classify(text), classifyTfidf(text));
    }
  } finally {
    rmSync(empty, { recursive: true, force: true });
  }
});

test('a model file with the wrong SHA-256 is refused (fallback to TF-IDF)', async () => {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'dm-bad-model-'));
  try {
    for (const f of Object.keys(MODEL_FILES)) {
      mkdirSync(path.dirname(path.join(dir, f)), { recursive: true });
      writeFileSync(path.join(dir, f), 'not the model');
    }
    const info = await initClassifier({ kind: 'embedding', modelDir: dir });
    assert.equal(info.backend, 'tfidf');
    assert.match(info.fallback, /SHA-256/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('unknown CLASSIFIER value keeps TF-IDF; tfidf is the default', async () => {
  const info = await initClassifier({ kind: 'bert' });
  assert.equal(info.backend, 'tfidf');
  assert.match(info.fallback, /unknown CLASSIFIER/);
  const back = await initClassifier({ kind: 'tfidf' });
  assert.equal(back.backend, 'tfidf');
  assert.equal(back.fallback, null);
  assert.deepEqual(await classify('COD available?'), classifyTfidf('COD available?'));

  const read = (env) => spawnSync(process.execPath, ['--input-type=module', '-e',
    "const { config } = await import('./src/config.js'); console.log(config.classifier);"],
  { cwd: path.resolve(import.meta.dirname, '..'), env: { ...process.env, CLASSIFIER: env }, encoding: 'utf8' }).stdout.trim();
  assert.equal(read(''), 'tfidf');
  assert.equal(read('Embedding'), 'embedding');
  assert.equal(modelInfo().backend, 'tfidf');
});
