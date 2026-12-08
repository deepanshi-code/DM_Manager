# ml/: intent classifier (Phase 2)

Sorts each customer DM into one of 11 intents (price, size, COD/shipping, complaint, spam, …). Label definitions and tie-break rules: [LABELS.md](LABELS.md).

> **About `data/challenge.csv` (131 messages, column `source` = "developer-written challenge set").** It was written by the developer **after seeing the model's known failure modes** (typos, Hinglish in Latin script, emojis, very short and multi-intent messages labelled by their primary intent per LABELS.md, and complaints phrased without the complaint keywords). It is used **only for evaluation**, never for training or tuning (`--corrections` also drops any correction that matches a challenge row). It is therefore a **stress test, not an unbiased estimate** of real-world accuracy. No row matches a train/test row after normalisation (checked by `analysis.py` on every run).

```bash
pip install -r ml/requirements.txt
python ml/generate_dataset.py     # synthetic data, split by template
python ml/train.py                # train + evaluate + export the model to the server
python ml/train.py --real ml/data/real/labelled.csv   # once you have real labels
python ml/analysis.py             # CIs, calibration, ablation, learning curve, challenge set -> reports/analysis.md (~1 min; read-only)
python ml/train.py --corrections corrections.csv          # retrain with agent corrections -> reports/corrections_retrain.md
python ml/train.py --corrections corrections.csv --export # ...and overwrite model.json + parity fixture
```

Tools for real data (full workflow: [data/real/README.md](data/real/README.md)):
```bash
python ml/anonymize.py raw.csv -o ml/data/real/anonymised.csv        # mask phone/email/UPI/handles/order IDs (add --names names.txt to mask known names; review rows flagged needs_review)
python ml/agreement.py sheet ml/data/real/anonymised.csv -n 50 -o ml/data/real/sheet.csv
python ml/agreement.py score ml/data/real/sheet.csv                   # % agreement + Cohen's kappa
npm run test:ml                                                       # 17 tests: these tools + the corrections merge (python -m unittest discover -s ml/tests)
```

`train.py` writes:
- `server/src/classifier/model.json`: the model the Node server runs (no Python at runtime)
- `server/test/fixtures/classifier_parity.json`: lets the JS tests check that Node gives the same probabilities as Python
- `ml/reports/phase2_evaluation.md`: the full evaluation, including the confusion matrix and error analysis

`analysis.py` changes nothing it does not own: it refits the deployed configuration (read from model.json), checks that it reproduces the parity-fixture probabilities, and writes `ml/reports/analysis.md`: 95% bootstrap CIs that resample whole templates (rows from one template are near-copies, so a row bootstrap would be too narrow), calibration (reliability table, ECE, Brier), a grouped-CV ablation of word vs keyword-rule features, a grouped-CV learning curve over the share of training templates, and the challenge-set results. Seeds are fixed, so re-running gives the same numbers.

## Retraining from agent corrections
1. Export `GET /api/labels.csv?corrected=1` (columns `id,text,intent,predicted,confidence,source,corrected,sent_at`) and **anonymise** it (`python ml/anonymize.py`).
2. `python ml/train.py --corrections that.csv` merges the corrected rows into **training only** (`ml/corrections.py`): the label is the `corrected` column (rows without a human correction are skipped), unknown labels are skipped, texts are compared after the model's normalisation, rows matching a **test or challenge** text are dropped (corrections never enter an evaluation set), duplicates of training rows are dropped (label conflicts are listed, the training label is kept), and copies inside the file that disagree are dropped. It refits the deployed configuration and writes before/after metrics on the unchanged test set and the challenge set to `ml/reports/corrections_retrain.md`. **model.json is not touched.**
3. Add `--export` to re-run the full pipeline (grouped-CV selection of features, C, threshold and τ_c) on the merged training data and overwrite `model.json` and the parity fixture; then run `npm test`.

`ml/tests/fixtures/corrections_example.csv` is an invented example in the server's format, for trying the command. It was written by the same developer as the challenge set, so its challenge-set "gains" are not evidence.

## Method in one paragraph
TF-IDF features (words, word pairs, and optionally character n-grams), plus "keyword rule matched" features, feed a logistic regression. The feature set and regularisation strength C are chosen by **5-fold cross-validation grouped by template, on training data only**. The confidence threshold is chosen from cross-validated training predictions (the lowest threshold with ≥ 90% precision). The test set is used **once**, for reporting. The server applies this policy: a matching complaint keyword always wins (a missed complaint loses URGENT priority); then, if the model's P(complaint) ≥ τ_c, label it a complaint even when another class is more probable; otherwise use the model if it's confident, otherwise the keyword rule, otherwise the model's guess flagged as low confidence. The same policy is implemented in `ml/train.py` (`policy_decide`) and in `server/src/classifier/index.js`, so the report measures what the server runs.

## Results so far (synthetic data, so read the caveats)

| Approach (test) | Accuracy | Macro-F1 | Complaint recall |
|---|---|---|---|
| Keyword rules (leaked, see below) | 76.6% | 79.0% | 54.1% |
| Words + char n-grams model | 56.6% | 54.3% | 5.4% |
| Server policy before the complaint fix (model if confident → rules → model) | 76.1% | 73.9% | 21.6% |
| Server policy (complaint keyword → model if confident → rules → model) | 79.2% | 78.1% | 54.1% |
| **Server policy + τ_c = 0.2 (complaint keyword → P(complaint) ≥ 0.2 → model if confident → rules → model)** | **79.2%** | **78.1%** | **54.1%** |

Test set: 380 synthetic rows (957 training rows). The complaint-first rule came from an independent pre-submission code review (26 confirmed defects, all fixed; see `docs/EVALUATION.md` section 6a): previously a low-confidence model guess could override a matching complaint keyword, so most complaints lost their URGENT priority. The review also fixed differences between the Python and Node keyword rules on Hindi, accented and trailing-newline text, and gaps in the anonymiser (3-3-4 phone groupings, less common UPI handles).

What these numbers show, and what they don't:
1. **Splitting by template matters.** The test set only contains phrasings the model never saw. A random row split would leak near-duplicate sentences and produce misleadingly high scores.
2. **Too little variety in the training data.** About 175 synthetic templates are not enough for a bag-of-words model to handle new phrasings. Hand-written domain keywords help more than character n-grams.
3. **The keyword rules are leaked.** They were written by someone who had seen every template, including the test ones. Any number that uses the rules is optimistic. The only leak-free estimate is the grouped-CV score of the words + char n-grams model (about 50% macro-F1).
4. **Complaints are the weak spot**, and also the most costly class to miss. Complaints are phrased in very different ways. Even with the complaint-first rule, complaint recall is only about half (54.1%), and that figure depends on the leaked rules; the model alone recalls 21.6%.

## How to improve it (in order of value)
1. **Real data.** Agents correct labels in the dashboard, and corrections are stored next to the prediction, so the model's mistakes stay measurable. Export with `GET /api/labels.csv?corrected=1`, **anonymise** it, save it as `ml/data/real/labelled.csv`, then retrain and evaluate with `--real`.
2. **Pretrained multilingual sentence embeddings** (a small transformer) instead of TF-IDF. These generalise to synonyms such as damaged, torn and broken without needing examples of each. Built into the server behind a flag but **not deployed**; see below.
3. **Cost-aware decisions for complaints** (implemented, re-tune on real data). τ_c minimises 5 × missed complaints + 1 × false alarms on grouped-CV training predictions of the model; it came out at 0.2. On the synthetic test set it changes no decision: every test complaint with P(complaint) ≥ 0.2 already matches a complaint keyword, and the 17 still missed have P(complaint) 0.08–0.11, i.e. no signal. The 5:1 cost ratio is an assumption. Details: [reports/phase2_evaluation.md](reports/phase2_evaluation.md).

## Embedding classifier in the server (`CLASSIFIER=embedding`, not deployed)

The Node server can run `paraphrase-multilingual-MiniLM-L12-v2` itself, but the hosted demo and the default stay on TF-IDF because the model failed two of its four go/no-go gates.

```bash
pip install -r ml/requirements-embeddings.txt
python ml/export_embedding.py   # Gate A + writes server/src/classifier/embedding_head.json,
                                # server/test/fixtures/embedding_parity.json, reports/embedding_deploy.md
npm run model:fetch             # downloads the pinned model files into server/.models/ (git-ignored), checks SHA-256
CLASSIFIER=embedding npm start  # or set it in server/.env; CLASSIFIER_MODEL_DIR overrides the folder
```

- **Model file.** Nothing is converted or uploaded by us. The model's own Hugging Face repo publishes int8 ONNX exports. We use `onnx/model_quint8_avx2.onnx` (113 MB, revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`). File hashes are stored in `embedding_head.json`. The signed `model_qint8_avx512_vnni.onnx` gave lower cosine similarity on this AVX2 laptop (mean 0.969, min 0.725), so it is not used.
- **Inference** (`server/src/classifier/embedding.js`). `@huggingface/transformers` provides the tokenizer and `onnxruntime-node` runs the model. The server embeds one text at a time, because dynamic int8 quantisation scales by tensor and padding would change results. Input is truncated to 128 tokens, then mean-pooled and L2-normalised to match sentence-transformers. The head is logistic regression, and the policy is the same as TF-IDF: complaint keyword → τ_c → confident model → rules → model guess. If files are missing or have the wrong hash, the server logs the problem and uses TF-IDF.
- **Head.** It is retrained on the int8 embeddings using the same steps as `embedding_baseline.py`. C, the threshold and τ_c are chosen on TRAIN only with template-grouped CV, giving C = 1, threshold 0.4 and τ_c 0.24.
- **Parity.** Across 60 texts, Node and Python differ by at most 5.5e-8 in embeddings and 7.1e-8 in probabilities, and all 60 decisions match (`server/test/embedding.test.js`). This test is skipped if the model has not been fetched.

| Gate | Criterion | Measured | |
|---|---|---|---|
| A1 | mean cosine(int8, PyTorch) ≥ 0.98 | 0.9927 (min 0.9321) | pass |
| A2 test | policy + τ_c macro-F1 within 2 pts of 78.2 % | 78.17 % | pass |
| A2 challenge | policy + τ_c macro-F1 within 3 pts of 63.0 % | 59.96 % | **fail** |
| B | peak RSS ≤ 400 MB, run like Render (`--max-old-space-size=192`, PGlite) | 614 MB after start, 601 MB after 500 DMs, peak 1,041 MB | **fail** |

Gate B details: the same TF-IDF server uses 271 MB after start, so the embedding model adds about 340 MB. Its JavaScript tokenizer alone uses about 270 MB RSS and 157 MB of the 192 MB heap cap. Per-message classify() latency is 8.4 ms median and 14.5 ms p95, and cold start is 13.5 s versus 10.0 s. Full numbers are in `docs/EVALUATION.md` §4. **To switch back:** use `CLASSIFIER=tfidf` or leave it unset (the default).

