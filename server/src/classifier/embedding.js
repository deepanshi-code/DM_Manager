// Embedding intent classifier (CLASSIFIER=embedding). Only imported when that flag is set, so the
// default TF-IDF server never loads onnxruntime or the transformer.
//
//   text -> tokenizer (tokenizer.json, max 128 tokens) -> int8 ONNX transformer (one text at a time)
//        -> mean of the token vectors over non-padding tokens -> L2 normalise   (= sentence-transformers)
//        -> logistic regression head from embedding_head.json -> softmax probabilities
//
// The model files are NOT in git. `npm run model:fetch` downloads them at a pinned Hugging Face
// revision into CLASSIFIER_MODEL_DIR and checks their SHA-256 against embedding_head.json; this file
// checks the ONNX hash again before loading it, so a wrong or truncated file is never used.
// The head (embedding_head.json) and the parity fixture are written by ml/export_embedding.py.
import { createHash } from 'node:crypto';
import { createReadStream, existsSync, readFileSync } from 'node:fs';
import path from 'node:path';

export const HEAD = JSON.parse(readFileSync(new URL('./embedding_head.json', import.meta.url), 'utf8'));

/** Files the embedding classifier needs, relative to the model directory, with their pinned hashes. */
export const MODEL_FILES = HEAD.model.files;

export async function sha256File(file) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(file)) hash.update(chunk);
  return hash.digest('hex');
}

/** Mean pooling over attention-mask positions, then L2 normalisation (sentence-transformers' recipe). */
export function meanPoolNormalise(hidden, mask, seqLen, dim) {
  const out = new Float64Array(dim);
  let count = 0;
  for (let t = 0; t < seqLen; t++) {
    if (!Number(mask[t])) continue;
    count++;
    const off = t * dim;
    for (let d = 0; d < dim; d++) out[d] += hidden[off + d];
  }
  const n = Math.max(count, 1e-9);
  let norm = 0;
  for (let d = 0; d < dim; d++) {
    out[d] /= n;
    norm += out[d] * out[d];
  }
  norm = Math.max(Math.sqrt(norm), 1e-12);
  for (let d = 0; d < dim; d++) out[d] /= norm;
  return out;
}

/** Logistic-regression head: softmax(coef · e + intercept). */
export function headProba(emb, head = HEAD) {
  const scores = head.coef.map((row, k) => {
    let s = head.intercept[k];
    for (let d = 0; d < row.length; d++) s += row[d] * emb[d];
    return s;
  });
  const max = Math.max(...scores);
  const exps = scores.map((s) => Math.exp(s - max));
  const total = exps.reduce((a, b) => a + b, 0);
  return exps.map((e) => e / total);
}

/**
 * Load tokenizer + ONNX model from `modelDir` (laid out like the Hugging Face repo, e.g.
 * <modelDir>/onnx/model_quint8_avx2.onnx). Throws with a clear message if anything is missing or wrong.
 * Returns { embed(text) -> Float64Array, proba(text) -> { classes, proba, embedding }, info }.
 */
export async function loadEmbeddingModel(modelDir) {
  const dir = path.resolve(modelDir);
  const missing = Object.keys(MODEL_FILES).filter((f) => !existsSync(path.join(dir, f)));
  if (missing.length) {
    throw new Error(`model files missing in ${dir}: ${missing.join(', ')} (run: npm run model:fetch)`);
  }
  const onnxPath = path.join(dir, HEAD.model.onnx_file);
  const onnxHash = await sha256File(onnxPath);
  if (onnxHash !== MODEL_FILES[HEAD.model.onnx_file].sha256) {
    throw new Error(`${HEAD.model.onnx_file} has SHA-256 ${onnxHash}, expected ${MODEL_FILES[HEAD.model.onnx_file].sha256} (run: npm run model:fetch)`);
  }

  const [{ AutoTokenizer, env }, ort] = await Promise.all([
    import('@huggingface/transformers'),
    import('onnxruntime-node'),
  ]);
  // Local files only: never download anything at runtime.
  env.allowRemoteModels = false;
  env.allowLocalModels = true;
  env.localModelPath = path.dirname(dir) + path.sep;
  const tokenizer = await AutoTokenizer.from_pretrained(path.basename(dir), { local_files_only: true });

  const session = await ort.InferenceSession.create(onnxPath, {
    executionProviders: ['cpu'],
    intraOpNumThreads: 1, // the free Render instance has a fraction of one CPU; also deterministic
    interOpNumThreads: 1,
    graphOptimizationLevel: 'all',
  });
  const needsTokenTypes = session.inputNames.includes('token_type_ids');
  const dim = HEAD.model.dim;

  async function embed(text) {
    // One text per run, no padding: dynamic int8 quantisation scales activations per tensor, so
    // batching padded texts would change the result (and Python computed the head's inputs this way).
    const enc = tokenizer(String(text));
    let ids = BigInt64Array.from(enc.input_ids.data, BigInt);
    // Truncate like Python's tokenizer (truncation=True, max_length=128): keep <s> + the first 126 tokens
    // + </s>. (transformers.js's own truncation cuts after adding special tokens, dropping the final </s>.)
    const max = HEAD.model.max_seq_length;
    if (ids.length > max) ids = BigInt64Array.from([...ids.subarray(0, max - 1), ids[ids.length - 1]]);
    const seqLen = ids.length;
    const mask = new BigInt64Array(seqLen).fill(1n); // one text, no padding
    const feeds = {
      input_ids: new ort.Tensor('int64', ids, [1, seqLen]),
      attention_mask: new ort.Tensor('int64', mask, [1, seqLen]),
    };
    if (needsTokenTypes) feeds.token_type_ids = new ort.Tensor('int64', new BigInt64Array(seqLen), [1, seqLen]);
    const out = await session.run(feeds);
    const hidden = out.last_hidden_state;
    const emb = meanPoolNormalise(hidden.data, mask, seqLen, dim);
    for (const t of Object.values(out)) t.dispose?.();
    return emb;
  }

  return {
    embed,
    async proba(text) {
      const embedding = await embed(text);
      return { classes: HEAD.classes, proba: headProba(embedding), embedding };
    },
    info: {
      modelId: HEAD.model.id,
      revision: HEAD.model.revision,
      onnxFile: HEAD.model.onnx_file,
      dir,
    },
  };
}
