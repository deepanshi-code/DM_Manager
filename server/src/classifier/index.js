// Intent classifier. Two interchangeable models, chosen by CLASSIFIER (server/src/config.js):
//
//   tfidf (default): the model trained in ml/train.py. No Python needed at runtime: the model is just
//     numbers (vocabulary, idf weights, coefficients) in model.json.
//       TF-IDF:  x_j = (1 + ln count_j) * idf_j, then scale x to unit length
//       LogReg:  score_k = coef_k · x + intercept_k,   proba = softmax(score)
//   embedding: multilingual sentence embeddings (int8 ONNX) + a logistic-regression head, see
//     embedding.js and ml/export_embedding.py. If its model files cannot be loaded, the server logs
//     the reason and falls back to tfidf, so it always starts.
//
// Both use the same decision policy, decide(). classify() is async because ONNX inference is.
import { readFileSync } from 'node:fs';
import { config } from '../config.js';
import { ANALYZERS, keywordIntent } from './features.js';

let model = null;
let loadError = null;

function load() {
  if (model || loadError) return;
  try {
    const raw = JSON.parse(readFileSync(new URL('./model.json', import.meta.url), 'utf8'));
    if (raw.format !== 'tfidf-logreg-v1' || !ANALYZERS[raw.analyzer]) {
      throw new Error(`Unsupported model format/analyzer: ${raw.format}/${raw.analyzer}`);
    }
    model = {
      ...raw,
      analyze: ANALYZERS[raw.analyzer],
      index: new Map(raw.features.map((f, i) => [f, i])),
    };
  } catch (err) {
    loadError = err;
    console.warn(`[classifier] model unavailable, using keyword rules only: ${err.message}`);
  }
}

// ---------- backend selection ----------
let active = { kind: 'tfidf' }; // or { kind: 'embedding', model }
let requested = 'tfidf';
let fallbackReason = null;
let ready = null;

/**
 * Choose and load the classifier backend. Called once at startup (src/index.js); classify() also
 * calls it lazily. Never throws: a failed embedding load logs the reason and keeps TF-IDF.
 * Calling it again re-initialises (used by tests).
 */
export function initClassifier({ kind = config.classifier, modelDir = config.classifierModelDir } = {}) {
  ready = (async () => {
    requested = String(kind || 'tfidf').toLowerCase();
    active = { kind: 'tfidf' };
    fallbackReason = null;
    if (requested === 'embedding') {
      try {
        const { loadEmbeddingModel, HEAD } = await import('./embedding.js');
        active = { kind: 'embedding', model: await loadEmbeddingModel(modelDir), head: HEAD };
      } catch (err) {
        fallbackReason = err.message;
        console.error(`[classifier] CLASSIFIER=embedding, but the embedding model could not be loaded: ${err.message}. `
          + 'FALLING BACK to the TF-IDF model.');
      }
    } else if (requested !== 'tfidf') {
      fallbackReason = `unknown CLASSIFIER "${kind}" (use tfidf or embedding)`;
      console.error(`[classifier] ${fallbackReason}; using the TF-IDF model.`);
    }
    return modelInfo();
  })();
  return ready;
}

export function modelInfo() {
  const backend = { backend: active.kind, requested, fallback: fallbackReason };
  if (active.kind === 'embedding') {
    const h = active.head;
    return {
      available: true,
      ...backend,
      analyzer: 'embedding',
      model: `${h.model.id}@${h.model.revision.slice(0, 7)} (${h.model.onnx_file})`,
      threshold: h.threshold,
      complaintThreshold: h.complaint_threshold ?? null,
      trainedAt: h.trained_at,
      classes: h.classes,
      testMetrics: h.test_metrics,
    };
  }
  load();
  if (!model) return { available: false, ...backend, error: loadError?.message };
  return {
    available: true,
    ...backend,
    analyzer: model.analyzer,
    threshold: model.threshold,
    complaintThreshold: model.complaint_threshold ?? null,
    trainedAt: model.trained_at,
    classes: model.classes,
    testMetrics: model.test_metrics,
  };
}

/** Class probabilities for one message, or null if no model is loaded. */
export function predictProba(text) {
  load();
  if (!model) return null;
  const counts = new Map();
  for (const f of model.analyze(text)) {
    const j = model.index.get(f);
    if (j !== undefined) counts.set(j, (counts.get(j) ?? 0) + 1);
  }
  const x = new Map();
  let norm = 0;
  for (const [j, c] of counts) {
    const v = (1 + Math.log(c)) * model.idf[j];
    x.set(j, v);
    norm += v * v;
  }
  norm = Math.sqrt(norm) || 1;
  const scores = model.coef.map((row, k) => {
    let s = model.intercept[k];
    for (const [j, v] of x) s += row[j] * (v / norm);
    return s;
  });
  const max = Math.max(...scores);
  const exps = scores.map((s) => Math.exp(s - max));
  const total = exps.reduce((a, b) => a + b, 0);
  return { classes: model.classes, proba: exps.map((e) => e / total) };
}

/**
 * The decision policy. Same as policy_decide() in ml/train.py, which evaluates it as "Server policy";
 * the parity test checks both give the same answer.
 *   1. a matching complaint keyword always wins
 *   2. cost-aware complaint step: P(complaint) >= complaintThreshold (tau_c) -> complaint, even if another
 *      class is more probable; lowConfidence when P(complaint) < threshold. tau_c is chosen in
 *      ml/train.py on grouped-CV training predictions, assuming a missed complaint costs 5x a false
 *      alarm (see ml/reports/phase2_evaluation.md). null/undefined disables this step.
 *   3. model, if its confidence >= threshold
 *   4. otherwise the keyword rule, if one matches
 *   5. otherwise the model's best guess, flagged lowConfidence
 * Returns { intent, confidence, source, lowConfidence }.
 */
export function decide(proba, classes, rule, threshold, complaintThreshold) {
  let best = 0;
  for (let k = 1; k < proba.length; k++) if (proba[k] > proba[best]) best = k;
  const confidence = proba[best];
  // A missed complaint loses URGENT priority, the costliest mistake this classifier can make.
  if (rule === 'complaint') return { intent: 'complaint', confidence, source: 'rules', lowConfidence: false };
  const kc = classes.indexOf('complaint');
  if (complaintThreshold != null && kc >= 0 && proba[kc] >= complaintThreshold) {
    return { intent: 'complaint', confidence: proba[kc], source: 'model', lowConfidence: proba[kc] < threshold };
  }
  if (confidence >= threshold) {
    return { intent: classes[best], confidence, source: 'model', lowConfidence: false };
  }
  if (rule) return { intent: rule, confidence, source: 'rules', lowConfidence: false };
  return { intent: classes[best], confidence, source: 'model', lowConfidence: true };
}

/** TF-IDF classification (synchronous). */
export function classifyTfidf(text) {
  const rule = keywordIntent(text);
  const p = predictProba(text);
  if (!p) {
    return rule
      ? { intent: rule, confidence: null, source: 'rules', lowConfidence: false }
      : { intent: 'unclassified', confidence: null, source: 'none', lowConfidence: true };
  }
  return decide(p.proba, p.classes, rule, model.threshold, model.complaint_threshold);
}

/** Classify one customer message with the active backend. Returns { intent, confidence, source, lowConfidence }. */
export async function classify(text) {
  if (!ready) initClassifier();
  await ready;
  if (active.kind === 'embedding') {
    try {
      const { classes, proba } = await active.model.proba(text);
      return decide(proba, classes, keywordIntent(text), active.head.threshold, active.head.complaint_threshold);
    } catch (err) {
      // One bad inference must not lose the message: label it with TF-IDF instead.
      console.error(`[classifier] embedding inference failed (${err.message}); used TF-IDF for this message`);
    }
  }
  return classifyTfidf(text);
}
