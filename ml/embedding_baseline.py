"""Offline baseline: pretrained multilingual sentence embeddings for the DM intent classifier.

    pip install -r ml/requirements-embeddings.txt
    python ml/embedding_baseline.py

Evaluation only. It does NOT touch server/ or the deployed model.json; it writes
ml/reports/embedding_baseline.md.

Compared models
  deployed  : the model the Node server runs, scored straight from server/src/classifier/model.json
              (TF-IDF word_hybrid + logistic regression, same maths as server/src/classifier/index.js).
  embedding : sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2, L2-normalised 384-d
              embeddings of the raw text -> logistic regression (class_weight balanced).
  combined  : [embedding (unit norm) | word_hybrid TF-IDF incl. keyword-rule features (unit norm)]
              -> logistic regression. Both blocks have L2 norm 1, so neither dominates by scale.
              The TF-IDF vectoriser is re-fitted inside every CV fold (no vocabulary/idf leakage).

Selection (TRAIN only, never test or challenge data), the same procedure as ml/train.py:
  - C by GroupKFold(5) over template_id, scored by macro-F1.
  - confidence threshold: lowest of [0, .2, ..., .8] with CV precision >= 90% on out-of-fold probabilities.
  - tau_c (complaint cut-off): minimise 5 x missed + 1 x false alarm for the model alone on the same
    out-of-fold probabilities, ties to the higher tau_c.
"""
import json
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Keep the Hugging Face cache inside the repo (git-ignored: ml/.cache/), unless the user set HF_HOME.
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import numpy as np  # noqa: E402
import psutil  # noqa: E402
import scipy.sparse as sp  # noqa: E402
from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import accuracy_score, classification_report, f1_score  # noqa: E402
from sklearn.model_selection import GroupKFold  # noqa: E402

from features import features as raw_features, word_hybrid_features  # noqa: E402
from train import (  # noqa: E402  (read-only reuse, so the policy matches the server exactly)
    COMPLAINT_THRESHOLD_GRID, MISSED_COMPLAINT_COST, TARGET_PRECISION, UNCLASSIFIED,
    apply_threshold, complaint_counts, coverage_and_precision, keyword_predict, load, load_rules,
    policy_decide,
)

MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
SEED = 0
C_GRID = [0.1, 1, 10, 100]
THRESHOLD_GRID = [0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]  # same grid as train.py
DATA = ROOT / "data"
SERVER_MODEL = ROOT.parent / "server" / "src" / "classifier" / "model.json"
PARITY = ROOT.parent / "server" / "test" / "fixtures" / "classifier_parity.json"
REPORT = ROOT / "reports" / "embedding_baseline.md"
RENDER_FREE_MB = 512
MODELS = ["deployed", "embedding", "combined"]
LABEL = {"deployed": "Deployed TF-IDF word_hybrid (model.json)",
         "embedding": "Embedding LR", "combined": "Embedding + word_hybrid TF-IDF LR"}


def pct(x):
    return f"{100 * x:.1f}%"


def mb(nbytes):
    return nbytes / 2 ** 20


def dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def rss_mb():
    return mb(psutil.Process().memory_info().rss)


def peak_mb():
    mi = psutil.Process().memory_info()
    return mb(getattr(mi, "peak_wset", mi.rss))  # peak working set on Windows; current RSS elsewhere


# ---------- deployed model, scored exactly like server/src/classifier/index.js ----------
class DeployedModel:
    def __init__(self, path: Path):
        self.spec = json.loads(path.read_text(encoding="utf-8"))
        s = self.spec
        assert s["analyzer"] == "word_hybrid", s["analyzer"]
        self.analyzer = {"word_hybrid": word_hybrid_features}[s["analyzer"]]
        self.index = {f: j for j, f in enumerate(s["features"])}
        self.idf = np.array(s["idf"])
        self.coef = np.array(s["coef"])
        self.intercept = np.array(s["intercept"])
        self.classes = np.array(s["classes"])
        self.threshold = s["threshold"]
        self.complaint_threshold = s.get("complaint_threshold")

    def predict_proba(self, texts):
        out = np.zeros((len(texts), len(self.classes)))
        for i, t in enumerate(texts):
            counts = {}
            for f in self.analyzer(t):
                j = self.index.get(f)
                if j is not None:
                    counts[j] = counts.get(j, 0) + 1
            x = np.zeros(len(self.idf))
            for j, c in counts.items():
                x[j] = (1 + np.log(c)) * self.idf[j]
            norm = np.linalg.norm(x) or 1.0
            z = self.coef @ (x / norm) + self.intercept
            z = np.exp(z - z.max())
            out[i] = z / z.sum()
        return out


# ---------- feature builders for CV / final fit ----------
def tfidf_vec():
    return TfidfVectorizer(analyzer=word_hybrid_features, sublinear_tf=True, min_df=2)


def make_features(kind, texts_fit, emb_fit, texts_apply_list, emb_apply_list):
    """Fit any data-dependent transform on the fit split only; return (X_fit, [X_apply...])."""
    if kind == "embedding":
        return emb_fit, list(emb_apply_list)
    vec = tfidf_vec().fit(texts_fit)
    if kind == "tfidf":
        return vec.transform(texts_fit), [vec.transform(t) for t in texts_apply_list]
    if kind == "ngram":  # rule-free TF-IDF (train.py's `ngram` analyzer), a leak-free reference
        vec = TfidfVectorizer(analyzer=raw_features, sublinear_tf=True, min_df=2).fit(texts_fit)
        return vec.transform(texts_fit), [vec.transform(t) for t in texts_apply_list]
    if kind == "combined":
        def comb(texts, emb):
            return sp.hstack([sp.csr_matrix(emb), vec.transform(texts)]).tocsr()
        return comb(texts_fit, emb_fit), [comb(t, e) for t, e in zip(texts_apply_list, emb_apply_list)]
    raise ValueError(kind)


def make_clf(C):
    return LogisticRegression(C=C, max_iter=5000, class_weight="balanced", random_state=SEED)


def grouped_cv(kind, C, texts, emb, y, groups, labels):
    """Template-grouped 5-fold CV on TRAIN. Returns (fold macro-F1 list, out-of-fold proba)."""
    texts = np.array(texts, dtype=object)
    oof = np.zeros((len(y), len(labels)))
    scores = []
    for tr, va in GroupKFold(n_splits=5).split(texts, y, groups):
        Xtr, (Xva,) = make_features(kind, list(texts[tr]), emb[tr], [list(texts[va])], [emb[va]])
        clf = make_clf(C).fit(Xtr, y[tr])
        assert list(clf.classes_) == labels
        p = clf.predict_proba(Xva)
        oof[va] = p
        # No `labels=`: like train.py's GridSearchCV scorer, average over the classes present in the fold
        # (truth or prediction). Two folds have no validation rows for one class.
        scores.append(f1_score(y[va], np.array(labels)[p.argmax(1)], average="macro", zero_division=0))
    return scores, oof


def choose_threshold(oof, y, classes):
    table = []
    for t in THRESHOLD_GRID:
        cov, prec = coverage_and_precision(list(y), apply_threshold(oof, classes, t))
        table.append({"threshold": t, "coverage": cov, "precision": prec})
    meeting = [r for r in table if r["precision"] >= TARGET_PRECISION]
    return (meeting[0]["threshold"] if meeting else 0.5), table


def choose_tau_c(oof, y, classes):
    p_c = oof[:, list(classes).index("complaint")]
    rows = []
    for tau in COMPLAINT_THRESHOLD_GRID:
        missed, fa, _, _ = complaint_counts(list(y), ["complaint" if p >= tau else "other" for p in p_c])
        rows.append((tau, MISSED_COMPLAINT_COST * missed + fa))
    best = min(c for _, c in rows)
    return max(t for t, c in rows if c == best)


def metrics(y_true, y_pred, labels):
    rep = classification_report(y_true, y_pred, labels=labels, zero_division=0, output_dict=True)
    cov, prec = coverage_and_precision(y_true, y_pred)
    return {"accuracy": accuracy_score(y_true, y_pred),
            "macro_f1": f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0),
            "coverage": cov, "precision_when_answered": prec,
            "complaint_precision": rep["complaint"]["precision"], "complaint_recall": rep["complaint"]["recall"],
            "complaint_counts": complaint_counts(y_true, y_pred), "report": rep}


def evaluate_set(texts, y, probas, classes, thresholds, taus, rules, labels):
    """Per model: model alone (argmax), model + threshold, server policy (no tau_c), server policy + tau_c."""
    rule_hits = [keyword_predict(rules, t) for t in texts]
    out = {"rules": metrics(y, rule_hits, labels)}
    preds = {"rules": rule_hits}
    for m in MODELS:
        P = probas[m]
        alone = list(classes[P.argmax(1)])
        thr = apply_threshold(P, classes, thresholds[m])
        pol = [policy_decide(row, classes, thresholds[m], r)[0] for row, r in zip(P, rule_hits)]
        pol_c = [policy_decide(row, classes, thresholds[m], r, taus[m])[0] for row, r in zip(P, rule_hits)]
        for name, pred in (("alone", alone), ("thr", thr), ("policy", pol), ("policy_c", pol_c)):
            out[f"{m}:{name}"] = metrics(y, pred, labels)
            preds[f"{m}:{name}"] = pred
    return out, preds


def summary_table(res, n_missed_ref, catches, title_suffix=""):
    lines = ["| Approach | Accuracy | Macro-F1 | Coverage | Complaint precision | Complaint recall | "
             f"Complaints missed | Of the {n_missed_ref} reference misses, caught |",
             "|---|---|---|---|---|---|---|---|"]
    order = [("rules", "Keyword rules alone")]
    for m in MODELS:
        order += [(f"{m}:alone", f"{LABEL[m]}: model alone (argmax)"),
                  (f"{m}:thr", f"{LABEL[m]}: model, threshold"),
                  (f"{m}:policy", f"Server policy with {LABEL[m]}"),
                  (f"{m}:policy_c", f"Server policy + τ_c with {LABEL[m]}")]
    for key, name in order:
        r = res[key]
        missed, _, _, total = r["complaint_counts"]
        lines.append(f"| {name} | {pct(r['accuracy'])} | {pct(r['macro_f1'])} | {pct(r['coverage'])} | "
                     f"{pct(r['complaint_precision'])} | {pct(r['complaint_recall'])} | {missed} of {total} | "
                     f"{catches.get(key, '-')} |")
    return lines


def per_class_table(res, keys, labels):
    head = "| Intent | " + " | ".join(f"{LABEL[k.split(':')[0]]} P / R" for k in keys) + " | Support |"
    lines = [head, "|---|" + "---|" * len(keys) + "---|"]
    for lab in labels:
        cells = [f"{pct(res[k]['report'][lab]['precision'])} / {pct(res[k]['report'][lab]['recall'])}" for k in keys]
        lines.append(f"| {lab} | " + " | ".join(cells) + f" | {int(res[keys[0]]['report'][lab]['support'])} |")
    return lines


def main():
    np.random.seed(SEED)
    t_start = time.time()
    train, test = load(DATA / "synthetic_train.csv"), load(DATA / "synthetic_test.csv")
    X_train = [r["text"] for r in train]
    y_train = np.array([r["intent"] for r in train])
    groups = [r["template_id"] for r in train]
    X_test = [r["text"] for r in test]
    y_test = [r["intent"] for r in test]
    labels = sorted(set(y_train))
    classes = np.array(labels)
    rules = load_rules()

    deployed = DeployedModel(SERVER_MODEL)
    assert list(deployed.classes) == labels

    # Sanity check: our scoring of model.json reproduces the parity fixture written by train.py.
    parity_diff = None
    if PARITY.exists():
        fx = json.loads(PARITY.read_text(encoding="utf-8"))
        ptexts = [s["text"] for s in fx["samples"]]
        parity_diff = float(np.abs(deployed.predict_proba(ptexts) - np.array([s["proba"] for s in fx["samples"]])).max())

    # ---------- embeddings ----------
    import torch
    import sentence_transformers
    import transformers
    from sentence_transformers import SentenceTransformer
    torch.manual_seed(SEED)
    torch.set_num_threads(max(1, os.cpu_count() or 1))

    rss_before = rss_mb()
    t0 = time.time()
    st = SentenceTransformer(MODEL_ID, device="cpu")
    load_s = time.time() - t0
    rss_loaded = rss_mb()
    n_params = sum(p.numel() for p in st.parameters())
    n_embed_params = st[0].auto_model.embeddings.word_embeddings.weight.numel()

    def embed(texts):
        return st.encode(texts, batch_size=32, normalize_embeddings=True, convert_to_numpy=True,
                         show_progress_bar=False).astype(np.float64)

    t0 = time.time()
    E_train = embed(X_train)
    E_test = embed(X_test)
    batch_s = (time.time() - t0) / (len(X_train) + len(X_test))
    # Single-message latency (what a server handling one DM at a time would see).
    st.encode(["warm up"], normalize_embeddings=True)
    lat = []
    for t in X_test[:100]:
        t0 = time.perf_counter()
        st.encode([t], normalize_embeddings=True, show_progress_bar=False)
        lat.append(time.perf_counter() - t0)
    lat = np.array(lat) * 1000
    rss_after = rss_mb()
    peak = peak_mb()

    challenge_path = DATA / "challenge.csv"
    challenge = load(challenge_path) if challenge_path.exists() else None
    if challenge:
        X_ch = [r["text"] for r in challenge]
        y_ch = [r["intent"] for r in challenge]
        E_ch = embed(X_ch)

    # ---------- grouped CV on TRAIN only ----------
    cv = {}
    for kind in ("embedding", "combined"):
        cv[kind] = {}
        for C in C_GRID:
            scores, oof = grouped_cv(kind, C, X_train, E_train, y_train, groups, labels)
            cv[kind][C] = {"mean": float(np.mean(scores)), "sd": float(np.std(scores, ddof=1)), "oof": oof,
                           "folds": scores}
    ngram_cv = {C: grouped_cv("ngram", C, X_train, E_train, y_train, groups, labels)[0] for C in C_GRID}
    ngram_C = max(ngram_cv, key=lambda C: (round(float(np.mean(ngram_cv[C])), 10), -C))
    Xn, Xn_app = make_features("ngram", X_train, None, [X_test] + ([X_ch] if challenge else []), [None, None])
    ngram_clf = make_clf(ngram_C).fit(Xn, y_train)
    ngram_test = metrics(y_test, list(ngram_clf.predict(Xn_app[0])), labels)
    ngram_ch = metrics(y_ch, list(ngram_clf.predict(Xn_app[1])), labels) if challenge else None
    deployed_C = deployed.spec["hyperparameters"]["C"]
    dep_scores, dep_oof = grouped_cv("tfidf", deployed_C, X_train, E_train, y_train, groups, labels)
    cv_deployed = {"mean": float(np.mean(dep_scores)), "sd": float(np.std(dep_scores, ddof=1))}

    best_C, thresholds, thr_tables, taus = {}, {}, {}, {}
    for kind in ("embedding", "combined"):
        best = max(cv[kind].items(), key=lambda kv: (round(kv[1]["mean"], 10), -kv[0]))
        best_C[kind] = best[0]
        thresholds[kind], thr_tables[kind] = choose_threshold(best[1]["oof"], y_train, classes)
        taus[kind] = choose_tau_c(best[1]["oof"], y_train, classes)
    thresholds["deployed"] = deployed.threshold
    taus["deployed"] = deployed.complaint_threshold
    dep_thr_check, _ = choose_threshold(dep_oof, y_train, classes)

    # ---------- final fits on all TRAIN ----------
    final = {}
    apply_texts = [X_test] + ([X_ch] if challenge else [])
    apply_emb = [E_test] + ([E_ch] if challenge else [])
    probas_test, probas_ch = {"deployed": deployed.predict_proba(X_test)}, {}
    if challenge:
        probas_ch["deployed"] = deployed.predict_proba(X_ch)
    for kind in ("embedding", "combined"):
        Xtr, Xapp = make_features(kind, X_train, E_train, apply_texts, apply_emb)
        clf = make_clf(best_C[kind]).fit(Xtr, y_train)
        final[kind] = clf
        probas_test[kind] = clf.predict_proba(Xapp[0])
        if challenge:
            probas_ch[kind] = clf.predict_proba(Xapp[1])

    # ---------- test evaluation (once) ----------
    res_test, preds_test = evaluate_set(X_test, y_test, probas_test, classes, thresholds, taus, rules, labels)
    # Reference: complaints the CURRENT server policy (deployed model + its tau_c) misses on test.
    ref_pred = preds_test["deployed:policy_c"]
    ref_missed = [i for i, (t, p) in enumerate(zip(y_test, ref_pred)) if t == "complaint" and p != "complaint"]
    catches = {k: f"{sum(preds_test[k][i] == 'complaint' for i in ref_missed)} of {len(ref_missed)}"
               for k in preds_test}

    res_ch = catches_ch = None
    if challenge:
        res_ch, preds_ch = evaluate_set(X_ch, y_ch, probas_ch, classes, thresholds, taus, rules, labels)
        ch_ref = [i for i, (t, p) in enumerate(zip(y_ch, preds_ch["deployed:policy_c"]))
                  if t == "complaint" and p != "complaint"]
        catches_ch = {k: f"{sum(preds_ch[k][i] == 'complaint' for i in ch_ref)} of {len(ch_ref)}" for k in preds_ch}

    # ---------- costs ----------
    hf_home = Path(os.environ["HF_HOME"])
    model_cache = hf_home / "hub" / ("models--" + MODEL_ID.replace("/", "--"))
    model_disk = dir_size(model_cache / "blobs") or dir_size(model_cache)
    model_files = sorted({p.name for p in (model_cache / "snapshots").rglob("*") if p.is_file()}) \
        if model_cache.exists() else []

    def pkg_size(mod):
        return dir_size(Path(mod.__file__).parent)

    import tokenizers
    import safetensors
    import huggingface_hub
    pkg_sizes = {m.__name__: mb(pkg_size(m)) for m in
                 (torch, transformers, sentence_transformers, tokenizers, safetensors, huggingface_hub)}
    versions = {m.__name__: m.__version__ for m in
                (torch, transformers, sentence_transformers, tokenizers, safetensors, huggingface_hub)}
    import sklearn
    versions["scikit-learn"] = sklearn.__version__
    versions["numpy"] = np.__version__
    runtime_s = time.time() - t_start

    # ---------- report ----------
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    md = [
        "# Offline baseline: multilingual sentence embeddings for the intent classifier",
        "",
        f"_Generated by `ml/embedding_baseline.py` on {now} (runtime {runtime_s:.0f} s). "
        f"Data: {len(train)} train / {len(test)} test rows, **synthetic**, split by template. "
        "Evaluation only: the deployed `server/src/classifier/model.json` and `server/` are unchanged._",
        "",
        "Reproduce:",
        "",
        "```bash",
        "pip install -r ml/requirements-embeddings.txt",
        "python ml/embedding_baseline.py",
        "```",
        "",
        f"The first run downloads `{MODEL_ID}` into `ml/.cache/huggingface/` (git-ignored; override with `HF_HOME`).",
        "",
        "> **Caveats.** (1) Synthetic data: the templates were written by one person, so results may not "
        "transfer to real DMs. (2) The keyword rules were written after seeing *all* templates, including the "
        "test ones, so every server-policy row and the word_hybrid / combined models (which use rule hits as "
        "features) are **optimistic** on the test set. The `Embedding LR` model uses no rules and no "
        "hand-written features, so its test score is leak-free with respect to the rules. (3) The test set is "
        "small (37 complaints), so a difference of one or two complaints is 3-5 points of recall.",
        "",
        "## Models",
        "",
        f"- **Deployed**: `model.json` (trained {deployed.spec['trained_at']}, analyzer `{deployed.spec['analyzer']}`, "
        f"C = {deployed_C}, threshold {deployed.threshold}, τ_c {deployed.complaint_threshold}). Its test "
        "probabilities are computed **directly from model.json** with the same maths as "
        "`server/src/classifier/index.js` (not re-trained)"
        + (f"; max |Δp| against the parity fixture written by train.py = {parity_diff:.1e}." if parity_diff is not None
           else "."),
        f"- **Embedding LR**: `{MODEL_ID}` ({n_params / 1e6:.1f} M parameters, 384-d, mean pooling), embeddings of "
        "the raw message text, L2-normalised → logistic regression (class_weight balanced, lbfgs).",
        "- **Combined**: [embedding (norm 1) | word_hybrid TF-IDF with keyword-rule features (norm 1)] → logistic "
        "regression. Equal block weighting (not tuned). TF-IDF re-fitted inside each CV fold.",
        "",
        "## Model selection: template-grouped 5-fold CV on TRAIN only",
        "",
        "Macro-F1 of the model alone (argmax), mean ± sd over the 5 folds (groups = template_id, `GroupKFold`, "
        "same folds as train.py). Differences between neighbouring C values are far smaller than the fold-to-fold "
        "sd, so the choice of C matters little.",
        "",
        "| C | Embedding LR | Combined |",
        "|---|---|---|",
    ]
    for C in C_GRID:
        e, c = cv["embedding"][C], cv["combined"][C]
        md.append(f"| {C:g} | {pct(e['mean'])} ± {pct(e['sd'])}{' ← chosen' if C == best_C['embedding'] else ''} | "
                  f"{pct(c['mean'])} ± {pct(c['sd'])}{' ← chosen' if C == best_C['combined'] else ''} |")
    md += [
        "",
        f"Reference, same folds: deployed configuration (word_hybrid TF-IDF, C = {deployed_C}) "
        f"{pct(cv_deployed['mean'])} ± {pct(cv_deployed['sd'])}. (train.py reports 79.0% for this configuration.) "
        f"Rule-free TF-IDF `ngram` reference: " + ", ".join(f"C={C:g} {pct(np.mean(v))} ± {pct(np.std(v, ddof=1))}"
                                                          for C, v in ngram_cv.items())
        + f"; chosen C = {ngram_C:g}, test accuracy {pct(ngram_test['accuracy'])}, macro-F1 "
        f"{pct(ngram_test['macro_f1'])}, complaint recall {pct(ngram_test['complaint_recall'])}. "
        "The word_hybrid and combined CV scores are inflated by the keyword rules, which were written after "
        "seeing the training templates; the embedding score is not.",
        "",
        "### Confidence threshold and τ_c (from out-of-fold TRAIN probabilities, same rules as train.py)",
        "",
        "Threshold = lowest value in {0, 0.2, …, 0.8} with CV precision ≥ 90%. τ_c = argmin 5 × missed complaints "
        "+ 1 × false alarms for the model alone, ties to the higher τ_c.",
        "",
        "| Threshold | Embedding coverage / precision | Combined coverage / precision |",
        "|---|---|---|",
    ]
    for re_, rc in zip(thr_tables["embedding"], thr_tables["combined"]):
        t = re_["threshold"]
        md.append(f"| {t} | {pct(re_['coverage'])} / {pct(re_['precision'])}"
                  f"{' ← chosen' if t == thresholds['embedding'] else ''} | {pct(rc['coverage'])} / "
                  f"{pct(rc['precision'])}{' ← chosen' if t == thresholds['combined'] else ''} |")
    md += [
        "",
        f"- Embedding LR: threshold {thresholds['embedding']}, τ_c {taus['embedding']}.",
        f"- Combined: threshold {thresholds['combined']}, τ_c {taus['combined']}.",
        f"- Deployed: threshold {thresholds['deployed']}, τ_c {taus['deployed']} (read from model.json; recomputing "
        f"the threshold on these folds gives {dep_thr_check}).",
        "",
        "## Test set (380 rows, reported once)",
        "",
        f"\"Reference misses\" = the {len(ref_missed)} test complaints the **current server policy** (deployed model "
        "+ τ_c) labels as something else; the last column counts how many of them each approach labels `complaint`.",
        "",
        *summary_table(res_test, len(ref_missed), catches),
        "",
        "- *Model alone* always answers. *Threshold* sends low-confidence messages to `unclassified` (counted as "
        "wrong in accuracy). *Server policy* = complaint keyword → model if confident → keyword rule → model "
        "guess (train.py `policy_decide`, mirrored in `server/src/classifier/index.js`); *+ τ_c* adds the "
        "P(complaint) ≥ τ_c step after the complaint keyword.",
        "",
        "### Per-class precision / recall, model alone (test)",
        "",
        *per_class_table(res_test, [f"{m}:alone" for m in MODELS], labels),
        "",
        "### Per-class precision / recall, server policy + τ_c (test)",
        "",
        *per_class_table(res_test, [f"{m}:policy_c" for m in MODELS], labels),
        "",
        "### The reference-missed complaints (failure analysis only)",
        "",
        "| Message | Deployed policy | Embedding alone | P_emb(complaint) | Combined alone | Embedding policy | Combined policy |",
        "|---|---|---|---|---|---|---|",
    ]
    k_c = labels.index("complaint")
    ref_templates = sorted({test[i]["template_id"] for i in ref_missed})
    md.insert(len(md) - 2, f"These {len(ref_missed)} misses come from {len(ref_templates)} test template(s) "
              f"({', '.join(ref_templates)}), so \"n of {len(ref_missed)}\" counts surface variants of a few "
              "phrasings, not independent errors.")
    md.insert(len(md) - 2, "")
    for i in ref_missed:
        md.append(f"| {X_test[i].replace('|', '/')} | {ref_pred[i]} | {preds_test['embedding:alone'][i]} | "
                  f"{probas_test['embedding'][i, k_c]:.2f} | {preds_test['combined:alone'][i]} | "
                  f"{preds_test['embedding:policy_c'][i]} | {preds_test['combined:policy_c'][i]} |")

    md += ["", "## Challenge set", ""]
    if challenge:
        md += [f"`ml/data/challenge.csv`: {len(challenge)} rows, "
               f"{sum(t == 'complaint' for t in y_ch)} complaints. Nothing was tuned on it. \"Reference misses\" "
               "here are the challenge complaints the current server policy misses.", "",
               *summary_table(res_ch, len(ch_ref), catches_ch),
               "",
               f"Rule-free TF-IDF `ngram` reference (C = {ngram_C:g}) on the challenge set: accuracy "
               f"{pct(ngram_ch['accuracy'])}, macro-F1 {pct(ngram_ch['macro_f1'])}, complaint recall "
               f"{pct(ngram_ch['complaint_recall'])}.",
               "", "### Per-class precision / recall, model alone (challenge)", "",
               *per_class_table(res_ch, [f"{m}:alone" for m in MODELS], labels),
               "", "### Per-class precision / recall, server policy + τ_c (challenge)", "",
               *per_class_table(res_ch, [f"{m}:policy_c" for m in MODELS], labels)]
    else:
        md.append("`ml/data/challenge.csv` was not available when this report was generated; re-run the script "
                  "once it exists and this section will be filled in.")

    est = {"fp32": n_params * 4, "fp16": n_params * 2, "int8": n_params * 1}
    md += [
        "",
        "## Practical costs (measured on this machine)",
        "",
        f"- Machine: {platform.platform()}, {platform.processor() or 'unknown CPU'}, {os.cpu_count()} logical CPUs, "
        f"Python {platform.python_version()}, torch {torch.__version__} (CPU).",
        f"- Model on disk (HF cache): **{mb(model_disk):.0f} MB** ({', '.join(model_files)}). "
        f"{n_params / 1e6:.1f} M parameters, of which {n_embed_params / 1e6:.1f} M are the 250k-token multilingual "
        "vocabulary embedding matrix.",
        f"- Python packages needed at inference: " + ", ".join(f"{k} {v:.0f} MB" for k, v in pkg_sizes.items())
        + f" (total ≈ {sum(pkg_sizes.values()):.0f} MB installed).",
        f"- Model load time: {load_s:.1f} s.",
        f"- Embedding time, batched (batch 32, {len(X_train) + len(X_test)} messages): **{batch_s * 1000:.1f} ms per message**.",
        f"- Embedding time, one message at a time (100 test messages after warm-up): median **{np.median(lat):.1f} ms**, "
        f"p95 {np.percentile(lat, 95):.1f} ms.",
        f"- Process memory (RSS): {rss_before:.0f} MB before loading the model (Python + numpy/sklearn/torch "
        f"imported), {rss_loaded:.0f} MB after loading, {rss_after:.0f} MB after embedding; peak working set "
        f"**{peak:.0f} MB**.",
        "- Timings are single runs on a laptop that was also running other jobs; between two runs during "
        "development the per-message times differed by up to ~3×, so read them as order-of-magnitude "
        "(tens of ms per message on CPU), not benchmarks. The first run also downloads the model, which "
        "dominates load time.",
        "",
        "### Could it run in the deployed Node server on Render's free plan (512 MB RAM)?",
        "",
        f"Not as measured here. The server is Node with no Python at runtime; this baseline needs Python + PyTorch "
        f"(≈ {sum(pkg_sizes.values()):.0f} MB of packages) and peaked at ≈ {peak:.0f} MB of RAM in this process "
        f"(which also holds the training data and scikit-learn), against {RENDER_FREE_MB} MB for the whole "
        "Node server. Alternatives, **not installed or measured** here:",
        "",
        "- **ONNX export + transformers.js (or onnxruntime-node) inside the Node server.** Weight size follows from the "
        f"parameter count: fp32 ≈ {mb(est['fp32']):.0f} MB, fp16 ≈ {mb(est['fp16']):.0f} MB, int8-quantised ≈ "
        f"{mb(est['int8']):.0f} MB. Runtime memory is typically 1.5-3× the weight file, so an int8 model "
        "(≈ 110-120 MB) might fit in 512 MB next to the server; fp32 very likely would not. Quantisation can cost "
        "accuracy, so the int8 model would need to be re-evaluated with this script's procedure. Community ONNX "
        "conversions of this model exist on the Hugging Face Hub; their exact sizes were not checked here.",
        "- **Vocabulary pruning**: ~80% of the parameters are the 250k-token embedding table; keeping only tokens "
        "that occur in English/Hinglish/Hindi DMs would shrink the model a lot, at the cost of custom tooling.",
        "- **A smaller English-only model** (e.g. all-MiniLM-L6-v2, ~22 M parameters, ~90 MB fp32) is much "
        "lighter but loses the multilingual / Devanagari coverage that motivates this experiment.",
        "- **Separate embedding service** (a Python worker or a hosted inference API) called by the Node server: "
        "keeps the Node process small but adds a network hop, a second deployment and, for hosted APIs, sending "
        "customer messages to a third party (a privacy decision, not only a technical one).",
        "- **Offline use only**: use embeddings to propose labels / find near-duplicates while building the real "
        "labelled set, and keep the TF-IDF model in production.",
        "",
        "## Conclusion",
        "",
    ]
    e_alone, d_alone, c_alone = res_test["embedding:alone"], res_test["deployed:alone"], res_test["combined:alone"]
    md += [
        f"- **Leak-free comparison** (no keyword rules involved): embedding LR scores {pct(cv['embedding'][best_C['embedding']]['mean'])} "
        f"grouped-CV macro-F1 on train and {pct(e_alone['macro_f1'])} macro-F1 on the unseen test templates, versus "
        f"the rule-free TF-IDF `ngram` model (words + char n-grams, no rules; C = {ngram_C:g} chosen on the same "
        f"folds) at {pct(np.mean(ngram_cv[ngram_C]))} CV / {pct(ngram_test['macro_f1'])} test (complaint recall "
        f"{pct(ngram_test['complaint_recall'])}). On this synthetic data, "
        "pretrained embeddings generalise to unseen phrasings far better than bag-of-words features learned from "
        "~175 templates.",
        f"- **Against the deployed model alone** (whose numbers are flattered by the leaked rules): test macro-F1 "
        f"{pct(d_alone['macro_f1'])} deployed vs {pct(e_alone['macro_f1'])} embedding vs {pct(c_alone['macro_f1'])} "
        f"combined; complaint recall {pct(d_alone['complaint_recall'])} vs {pct(e_alone['complaint_recall'])} vs "
        f"{pct(c_alone['complaint_recall'])}.",
        f"- **Server policy + τ_c**: macro-F1 {pct(res_test['deployed:policy_c']['macro_f1'])} (deployed) vs "
        f"{pct(res_test['embedding:policy_c']['macro_f1'])} (embedding) vs {pct(res_test['combined:policy_c']['macro_f1'])} "
        f"(combined); complaint recall {pct(res_test['deployed:policy_c']['complaint_recall'])} vs "
        f"{pct(res_test['embedding:policy_c']['complaint_recall'])} vs {pct(res_test['combined:policy_c']['complaint_recall'])}, "
        f"complaint precision {pct(res_test['deployed:policy_c']['complaint_precision'])} vs "
        f"{pct(res_test['embedding:policy_c']['complaint_precision'])} vs {pct(res_test['combined:policy_c']['complaint_precision'])}. "
        f"Of the {len(ref_missed)} complaints the current policy misses, the embedding policy catches "
        f"{catches['embedding:policy_c']} and the combined policy {catches['combined:policy_c']}.",
        *([f"- **Challenge set** ({len(challenge)} developer-written rows, nothing tuned on it; keyword rules alone "
           f"reach only {pct(res_ch['rules']['macro_f1'])} macro-F1 there): model alone macro-F1 "
           f"{pct(res_ch['deployed:alone']['macro_f1'])} deployed vs {pct(res_ch['embedding:alone']['macro_f1'])} "
           f"embedding vs {pct(res_ch['combined:alone']['macro_f1'])} combined; server policy + τ_c "
           f"{pct(res_ch['deployed:policy_c']['macro_f1'])} vs {pct(res_ch['embedding:policy_c']['macro_f1'])} vs "
           f"{pct(res_ch['combined:policy_c']['macro_f1'])}; complaint recall (policy + τ_c) "
           f"{pct(res_ch['deployed:policy_c']['complaint_recall'])} vs {pct(res_ch['embedding:policy_c']['complaint_recall'])} "
           f"vs {pct(res_ch['combined:policy_c']['complaint_recall'])}. This is where the difference shows: when the "
           "leaked rules stop helping, the TF-IDF models collapse and the embedding model degrades much less. Adding "
           "the TF-IDF/rule block (combined) does not raise macro-F1 over embeddings alone here; a plausible reason "
           "is that CV on rule-friendly training templates rewards leaning on the rule features. One author wrote this set too, and it is small "
           f"({sum(t == 'complaint' for t in y_ch)} complaints), so treat it as a stress test, not an estimate."]
          if challenge else []),
        "- **Caveat**: the test and train templates come from the same author and generator, so 'unseen phrasing' "
        "here is narrower than real customer language (typos, mixed scripts, long multi-intent messages, sarcasm). "
        "These results justify trying embeddings on real, anonymised, labelled DMs (`--real` workflow); they do "
        "not show that embeddings will beat the deployed model in production. Deployment also has a real cost "
        "(see above): only a quantised ONNX model is plausibly within the 512 MB free plan.",
        "",
        "## Environment",
        "",
        "Pinned in `ml/requirements-embeddings.txt`: " + ", ".join(f"{k} {v}" for k, v in versions.items()) + ".",
        f"Seeds: numpy / torch / LogisticRegression random_state = {SEED}; GroupKFold is deterministic.",
        "",
    ]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(md), encoding="utf-8")

    # ---------- console summary ----------
    print(f"parity max diff {parity_diff}")
    for kind in ("embedding", "combined"):
        print(kind, {C: f"{pct(v['mean'])}±{pct(v['sd'])}" for C, v in cv[kind].items()},
              "best C", best_C[kind], "thr", thresholds[kind], "tau_c", taus[kind])
    print("ngram CV", {C: pct(np.mean(v)) for C, v in ngram_cv.items()}, "C", ngram_C, "test mF1",
          pct(ngram_test["macro_f1"]), "acc", pct(ngram_test["accuracy"]), "cR", pct(ngram_test["complaint_recall"]))
    print("deployed config CV", pct(cv_deployed["mean"]), "±", pct(cv_deployed["sd"]), "thr check", dep_thr_check)
    for name, res, cat in (("TEST", res_test, catches), ("CHALLENGE", res_ch, catches_ch)):
        if res is None:
            print(name, "not available")
            continue
        print(name)
        for k, r in res.items():
            print(f"  {k:<22} acc {pct(r['accuracy']):>6} mF1 {pct(r['macro_f1']):>6} cov {pct(r['coverage']):>6} "
                  f"cP {pct(r['complaint_precision']):>6} cR {pct(r['complaint_recall']):>6} "
                  f"counts {r['complaint_counts']} ref-caught {cat.get(k, '-')}")
    print(f"model disk {mb(model_disk):.0f} MB files {model_files}; params {n_params}")
    print(f"pkg sizes {pkg_sizes}")
    print(f"load {load_s:.1f}s batch {batch_s * 1000:.1f} ms/msg single median {np.median(lat):.1f} ms "
          f"p95 {np.percentile(lat, 95):.1f} ms; rss {rss_before:.0f}/{rss_loaded:.0f}/{rss_after:.0f} peak {peak:.0f} MB")
    print("versions", versions)
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
