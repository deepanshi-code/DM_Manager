"""Statistical analysis of the DEPLOYED intent classifier. Writes ml/reports/analysis.md.

    python ml/analysis.py            # ~1-2 minutes, no network, fixed seeds

It does not change the deployed model. It refits the deployed configuration (feature set, C, threshold
and tau_c read from server/src/classifier/model.json) on the unchanged training data and first checks
that the refit reproduces the probabilities in server/test/fixtures/classifier_parity.json, so every
number below is about the model the server runs. Nothing here is tuned on the test set or the
challenge set: they are only scored.

Sections
  1. 95% bootstrap CIs on TEST, resampling whole TEMPLATES (stratified by intent), because the ~10 rows
     generated from one template are near-copies and are not independent evidence.
  2. Calibration on TEST (+ grouped-CV TRAIN for comparison): reliability table, ECE, Brier score.
  3. Ablation, grouped 5-fold CV on TRAIN: word n-grams vs keyword-rule features vs both.
  4. Learning curve, grouped 5-fold CV on TRAIN: macro-F1 vs share of training templates.
  5. Challenge set (ml/data/challenge.csv): developer-written stress test, evaluation only.
"""
import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import GroupKFold, cross_val_predict

sys.path.insert(0, str(Path(__file__).resolve().parent))

import train as T  # noqa: E402
from corrections import merge_corrections, norm_key, read_corrections  # noqa: E402
from features import features, rule_hits, tokens, word_hybrid_features  # noqa: E402

ROOT = T.ROOT
DATA = ROOT / "data"
MODEL_JSON = T.SERVER_CLASSIFIER / "model.json"
PARITY_JSON = ROOT.parent / "server" / "test" / "fixtures" / "classifier_parity.json"
CHALLENGE = DATA / "challenge.csv"
SEED = 20261206
N_BOOT = 2000
C_GRID = [0.3, 1, 3, 10, 30, 100]
FRACTIONS = [0.2, 0.4, 0.6, 0.8, 1.0]
LC_REPEATS = 5
UNC = T.UNCLASSIFIED


# ---------- feature sets for the ablation (module-level so they are picklable/clonable) ----------
def word_only_features(text):
    """Word unigrams + bigrams only (word_hybrid without the k: rule features)."""
    return [f for f in features(text) if not f.startswith("c:")]


def rule_only_features(text):
    """Keyword-rule hits only, plus an explicit 'no rule matched' indicator."""
    return [f"k:{i}" for i in rule_hits(text)] or ["k:<none>"]


ABLATION = [
    ("word n-grams only (w:, b:)", word_only_features),
    ("keyword-rule features only (k:)", rule_only_features),
    ("both = word_hybrid (deployed)", word_hybrid_features),
    ("reference: words + char n-grams, no rules (ngram)", features),
]


# ---------- data / model ----------
def deployed_config():
    m = json.loads(MODEL_JSON.read_text(encoding="utf-8"))
    return {"analyzer": m["analyzer"], "C": m["hyperparameters"]["C"], "threshold": m["threshold"],
            "tau_c": m.get("complaint_threshold"), "classes": m["classes"], "trained_at": m["trained_at"]}


def fit(train_rows, analyzer_fn, C):
    return T.build_pipeline().set_params(tfidf__analyzer=analyzer_fn, clf__C=C).fit(
        [r["text"] for r in train_rows], [r["intent"] for r in train_rows])


def parity_check(model):
    fx = json.loads(PARITY_JSON.read_text(encoding="utf-8"))
    texts = [s["text"] for s in fx["samples"]]
    want = np.array([s["proba"] for s in fx["samples"]])
    got = model.predict_proba(texts)
    assert list(model.classes_) == fx["classes"]
    return float(np.abs(got - want).max()), len(texts)


def predict_systems(model, rules, texts, threshold, tau_c):
    """Predictions of every system compared in this report, plus the model's probabilities."""
    proba = model.predict_proba(texts)
    classes = model.classes_
    rule = [T.keyword_predict(rules, t) for t in texts]
    systems = {
        "Server policy (deployed)": [T.policy_decide(p, classes, threshold, r, tau_c)[0] for p, r in zip(proba, rule)],
        "Model alone (argmax, always answers)": list(classes[proba.argmax(axis=1)]),
        f"Model alone (threshold {threshold}, else unclassified)": T.apply_threshold(proba, classes, threshold),
        "Keyword baseline (leaked)": rule,
    }
    return proba, systems, rule


# ---------- fast metrics on integer-coded labels ----------
class Coder:
    def __init__(self, labels):
        self.labels = list(labels)
        self.idx = {l: i for i, l in enumerate(self.labels)}
        self.unc = len(self.labels)
        self.k_c = self.idx["complaint"]

    def encode(self, seq):
        return np.array([self.idx.get(s, self.unc) for s in seq])


def metrics(coder, y, p):
    """accuracy, macro-F1 over the 11 intents (unclassified counts as a wrong answer), complaint recall.
    Same definitions as sklearn accuracy_score / f1_score(average='macro', labels=..., zero_division=0)."""
    K = len(coder.labels)
    acc = float(np.mean(y == p))
    f1s = []
    for k in range(K):
        tp = np.sum((y == k) & (p == k))
        fp = np.sum((y != k) & (p == k))
        fn = np.sum((y == k) & (p != k))
        den = 2 * tp + fp + fn
        f1s.append(2 * tp / den if den else 0.0)
    n_c = np.sum(y == coder.k_c)
    rec_c = float(np.sum((y == coder.k_c) & (p == coder.k_c)) / n_c) if n_c else float("nan")
    return {"accuracy": acc, "macro_f1": float(np.mean(f1s)), "complaint_recall": rec_c}


def cluster_sampler(groups, strata, rng):
    """Stratified cluster bootstrap: within each intent, draw as many templates as it has, with
    replacement, and take all rows of every drawn template. Keeps the per-intent template count fixed
    (as in the test design), so every resample contains complaints."""
    groups = np.asarray(groups)
    by_group = {g: np.flatnonzero(groups == g) for g in np.unique(groups)}
    stratum_groups = {}
    for g, s in zip(groups, strata):
        stratum_groups.setdefault(s, set()).add(g)
    stratum_groups = {s: sorted(v) for s, v in stratum_groups.items()}

    def draw():
        parts = []
        for gs in stratum_groups.values():
            for g in rng.choice(len(gs), size=len(gs), replace=True):
                parts.append(by_group[gs[g]])
        return np.concatenate(parts)
    return draw, {s: len(v) for s, v in stratum_groups.items()}


def row_sampler(strata, rng):
    """Stratified row bootstrap (for the challenge set, whose rows were written one by one)."""
    strata = np.asarray(strata)
    by = [np.flatnonzero(strata == s) for s in np.unique(strata)]

    def draw():
        return np.concatenate([rng.choice(ix, size=len(ix), replace=True) for ix in by])
    return draw


def bootstrap(coder, y, preds, draw, n_boot, pairs=()):
    """Point estimates + 95% percentile CIs for every system and metric, using the SAME resamples for all
    systems, so paired differences (pairs = [(a, b), ...]) get their own CI."""
    names = list(preds)
    point = {n: metrics(coder, y, preds[n]) for n in names}
    keys = ["accuracy", "macro_f1", "complaint_recall"]
    samples = {n: {k: [] for k in keys} for n in names}
    diffs = {pr: {k: [] for k in keys} for pr in pairs}
    for _ in range(n_boot):
        idx = draw()
        m = {n: metrics(coder, y[idx], preds[n][idx]) for n in names}
        for n in names:
            for k in keys:
                samples[n][k].append(m[n][k])
        for a, b in pairs:
            for k in keys:
                diffs[(a, b)][k].append(m[a][k] - m[b][k])

    def ci(v):
        return tuple(float(x) for x in np.nanpercentile(np.array(v, dtype=float), [2.5, 97.5]))
    out = {n: {k: (point[n][k],) + ci(samples[n][k]) for k in keys} for n in names}
    out_d = {pr: {k: (point[pr[0]][k] - point[pr[1]][k],) + ci(diffs[pr][k]) for k in keys} for pr in pairs}
    return out, out_d


# ---------- calibration ----------
def calibration(proba, classes, y_true, n_bins=10):
    classes = np.asarray(classes)
    conf = proba.max(axis=1)
    correct = classes[proba.argmax(axis=1)] == np.asarray(y_true)
    b = np.minimum((conf * n_bins).astype(int), n_bins - 1)
    rows, ece = [], 0.0
    for i in range(n_bins):
        m = b == i
        n = int(m.sum())
        if n:
            gap = abs(correct[m].mean() - conf[m].mean())
            ece += n / len(conf) * gap
            rows.append((i / n_bins, (i + 1) / n_bins, n, float(conf[m].mean()), float(correct[m].mean()), float(gap)))
        else:
            rows.append((i / n_bins, (i + 1) / n_bins, 0, None, None, None))
    onehot = (np.asarray(y_true)[:, None] == classes[None, :]).astype(float)
    brier = float(np.mean(np.sum((proba - onehot) ** 2, axis=1)))
    return rows, float(ece), brier


def confident_precision(proba, classes, y_true, threshold):
    classes = np.asarray(classes)
    conf = proba.max(axis=1)
    m = conf >= threshold
    correct = classes[proba.argmax(axis=1)] == np.asarray(y_true)
    return int(m.sum()), float(correct[m].mean()) if m.any() else float("nan"), float(conf[m].mean()) if m.any() else float("nan")


# ---------- grouped CV experiments on TRAIN ----------
def cv_f1(y_true, y_pred):
    """Macro-F1 over the labels present in the fold (y_true or y_pred), i.e. exactly the `f1_macro` scorer
    train.py's GridSearchCV used for model selection. GroupKFold is not stratified: 2 of the 5 template
    folds contain no availability / cod_shipping template, and averaging an always-zero F1 for an absent
    class would understate every variant equally."""
    return f1_score(y_true, y_pred, average="macro", zero_division=0)


def grouped_cv_scores(X, y, groups, analyzer_fn, C, splits):
    scores = []
    for tr, va in splits:
        m = T.build_pipeline().set_params(tfidf__analyzer=analyzer_fn, clf__C=C).fit([X[i] for i in tr], y[tr])
        scores.append(cv_f1(y[va], m.predict([X[i] for i in va])))
    return np.array(scores)


def learning_curve(X, y, groups, intents_of_group, analyzer_fn, C, splits, fractions, repeats, seed):
    groups = np.asarray(groups)
    out = {}
    for frac in fractions:
        scores, n_templates, n_rows = [], [], []
        for fold, (tr, va) in enumerate(splits):
            tr_groups = sorted(set(groups[tr]))
            by_intent = {}
            for g in tr_groups:
                by_intent.setdefault(intents_of_group[g], []).append(g)
            for rep in range(repeats if frac < 1.0 else 1):
                rng = np.random.default_rng([seed, fold, rep, int(round(frac * 100))])
                keep = set()
                for gs in by_intent.values():
                    k = max(1, int(round(frac * len(gs))))
                    keep.update(rng.choice(gs, size=k, replace=False).tolist())
                sub = [i for i in tr if groups[i] in keep]
                m = T.build_pipeline().set_params(tfidf__analyzer=analyzer_fn, clf__C=C).fit(
                    [X[i] for i in sub], y[sub])
                scores.append(cv_f1(y[va], m.predict([X[i] for i in va])))
                n_templates.append(len(keep))
                n_rows.append(len(sub))
        out[frac] = (float(np.mean(scores)), float(np.std(scores, ddof=1)) if len(scores) > 1 else 0.0,
                     float(np.mean(n_templates)), float(np.mean(n_rows)), len(scores))
    return out


# ---------- challenge-set hygiene ----------
def overlap_check(challenge, reference):
    ref_keys = {}
    for r in reference:
        ref_keys.setdefault(norm_key(r["text"]), r["text"])
    exact = [(c["text"], ref_keys[norm_key(c["text"])]) for c in challenge if norm_key(c["text"]) in ref_keys]
    seen, dup = {}, []
    for c in challenge:
        k = norm_key(c["text"])
        if k in seen:
            dup.append((c["text"], seen[k]))
        seen.setdefault(k, c["text"])
    ref_sets = [(set(tokens(r["text"])), r["text"]) for r in reference]
    near = []
    for c in challenge:
        s = set(tokens(c["text"]))
        best = max(((len(s & t) / len(s | t) if (s | t) else 0.0), txt) for t, txt in ref_sets)
        near.append((best[0], c["text"], best[1]))
    near.sort(reverse=True)
    return exact, dup, near


# ---------- markdown helpers ----------
def pct(x):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{100 * x:.1f}%"


def ci_cell(t):
    return f"{pct(t[0])} [{pct(t[1])}, {pct(t[2])}]"


def dpp(t):
    return f"{100 * t[0]:+.1f} pp [{100 * t[1]:+.1f}, {100 * t[2]:+.1f}]"


def esc(s):
    return s.replace("|", "/").replace("\n", " ")


def evaluate_set(coder, model, rules, rows, cfg):
    X = [r["text"] for r in rows]
    y = [r["intent"] for r in rows]
    proba, systems, rule = predict_systems(model, rules, X, cfg["threshold"], cfg["tau_c"])
    return X, y, proba, systems, rule


def per_class_recall(y, pred, labels):
    out = {}
    for l in labels:
        n = sum(t == l for t in y)
        out[l] = (sum(t == p == l for t, p in zip(y, pred)) / n if n else float("nan"), n)
    return out


# ---------- corrections: before/after report (called from train.py --corrections) ----------
def corrections_report(corrections_path, train, test, export_requested=False):
    """Merge corrections into TRAIN only, refit the deployed configuration, and compare before/after on the
    unchanged test set and the challenge set. Writes ml/reports/corrections_retrain.md. Returns merged train."""
    cfg = deployed_config()
    labels = sorted({r["intent"] for r in train})
    challenge = T.load(CHALLENGE) if CHALLENGE.exists() else []
    merged, stats = merge_corrections(train, test, read_corrections(corrections_path), challenge, labels)
    rules = T.load_rules()
    coder = Coder(labels)
    analyzer = T.ANALYZERS[cfg["analyzer"]]
    before = fit(train, analyzer, cfg["C"])
    after = fit(merged, analyzer, cfg["C"]) if stats["added"] else before
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    md = [
        "# Retraining with agent corrections: before / after",
        "",
        f"_Generated by `python ml/train.py --corrections {Path(corrections_path).as_posix()}` on {stamp}._",
        "",
        f"Configuration held fixed at the deployed one (`{cfg['analyzer']}`, C = {cfg['C']}, threshold "
        f"{cfg['threshold']}, τ_c = {cfg['tau_c']}) so that the only change is the training data. Corrections "
        "enter TRAINING only; the test set and the challenge set are unchanged and are only scored. "
        + ("`--export` was passed: train.py then re-runs the full pipeline (grouped-CV selection of feature set, "
           "C, threshold and τ_c) on the merged training data and overwrites model.json and the parity fixture."
           if export_requested else
           "`--export` was NOT passed: model.json and the parity fixture were not touched."),
        "",
        "## Merge",
        "",
        "| | Rows |",
        "|---|---|",
        f"| Rows in corrections file | {stats['input_rows']} |",
        f"| Skipped: no human correction (empty `corrected`) | {stats['not_corrected']} |",
        f"| Skipped: label not one of the {len(labels)} intents | {stats['invalid_label']} |",
        f"| Skipped: empty text | {stats['empty_text']} |",
        f"| Dropped: same normalised text as a TEST row | {stats['in_test']} |",
        f"| Dropped: same normalised text as a CHALLENGE row | {stats['in_challenge']} |",
        f"| Dropped: duplicate of a TRAIN row | {stats['duplicate_of_train']} (label conflicts: {len(stats['conflicts_with_train'])}) |",
        f"| Dropped: repeated inside the corrections file | {stats['duplicate_in_corrections']} |",
        f"| Dropped: copies with conflicting labels | {len(stats['conflicting_corrections'])} texts |",
        f"| **Added to training** | **{stats['added']}** |",
        "",
        f"Training rows: {len(train)} → {len(merged)}. Test rows: {len(test)} (unchanged). "
        f"Challenge rows: {len(challenge)} (unchanged).",
        "",
    ]
    if stats["conflicts_with_train"]:
        md += ["Corrections that contradict an existing training label (training label kept):", "",
               "| Text | Correction | Train label |", "|---|---|---|",
               *[f"| {esc(c['text'])} | {c['correction']} | {c['train']} |" for c in stats["conflicts_with_train"]], ""]
    added_by_intent = {}
    for r in merged[len(train):]:
        added_by_intent[r["intent"]] = added_by_intent.get(r["intent"], 0) + 1
    if added_by_intent:
        md += ["Added rows by intent: " + ", ".join(f"{k} {v}" for k, v in sorted(added_by_intent.items())), ""]
    results = {}
    for set_name, rows in (("Test (synthetic, unchanged)", test), ("Challenge (developer-written)", challenge)):
        if not rows:
            continue
        md += [f"## {set_name}", "", "| System | Accuracy before → after | Macro-F1 before → after | "
               "Complaint recall before → after |", "|---|---|---|---|"]
        res_b = evaluate_set(coder, before, rules, rows, cfg)
        res_a = evaluate_set(coder, after, rules, rows, cfg)
        y = coder.encode(res_b[1])
        for name in res_b[3]:
            mb = metrics(coder, y, coder.encode(res_b[3][name]))
            ma = metrics(coder, y, coder.encode(res_a[3][name]))
            results[(set_name, name)] = (mb, ma)
            md.append(f"| {name} | {pct(mb['accuracy'])} → {pct(ma['accuracy'])} | {pct(mb['macro_f1'])} → "
                      f"{pct(ma['macro_f1'])} | {pct(mb['complaint_recall'])} → {pct(ma['complaint_recall'])} |")
        md.append("")
    md += ["Caveats: corrections come from the cases agents chose to fix, so they over-represent the model's "
           "mistakes; the challenge set was written by the developer and is a stress test, not an unbiased "
           "estimate. If the corrections were written by the same person who wrote the challenge set (true for "
           "the invented example file `ml/tests/fixtures/corrections_example.csv`, which only demonstrates the "
           "pipeline), challenge-set gains are not independent evidence: that person knows which phrasings the "
           "challenge set contains. The keyword baseline does not learn, so it never changes.", ""]
    T.REPORTS.mkdir(exist_ok=True)
    (T.REPORTS / "corrections_retrain.md").write_text("\n".join(md), encoding="utf-8")
    for (set_name, name), (mb, ma) in results.items():
        print(f"[{set_name}] {name:<55} macroF1 {pct(mb['macro_f1'])} -> {pct(ma['macro_f1'])}  "
              f"complaint-recall {pct(mb['complaint_recall'])} -> {pct(ma['complaint_recall'])}")
    print(f"corrections: {stats['added']} added of {stats['input_rows']}; wrote {T.REPORTS / 'corrections_retrain.md'}")
    return merged, stats


# ---------- main ----------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--boot", type=int, default=N_BOOT, help="bootstrap resamples (default %(default)s)")
    ap.add_argument("--out", type=Path, default=T.REPORTS / "analysis.md")
    args = ap.parse_args(argv)

    cfg = deployed_config()
    train = T.load(DATA / "synthetic_train.csv")
    test = T.load(DATA / "synthetic_test.csv")
    challenge = T.load(CHALLENGE)
    labels = sorted({r["intent"] for r in train})
    assert labels == cfg["classes"]
    coder = Coder(labels)
    rules = T.load_rules()
    analyzer = T.ANALYZERS[cfg["analyzer"]]

    model = fit(train, analyzer, cfg["C"])
    parity_diff, parity_n = parity_check(model)
    assert parity_diff < 1e-4, f"refit does not reproduce the deployed model (max |dp| = {parity_diff})"

    # ---- 1. bootstrap CIs on test ----
    X_test, y_test, proba_test, sys_test, _ = evaluate_set(coder, model, rules, test, cfg)
    y_int = coder.encode(y_test)
    preds_int = {n: coder.encode(p) for n, p in sys_test.items()}
    for n, p in sys_test.items():  # fast metrics == sklearn
        assert abs(metrics(coder, y_int, preds_int[n])["macro_f1"]
                   - f1_score(y_test, p, labels=labels, average="macro", zero_division=0)) < 1e-12
        assert abs(metrics(coder, y_int, preds_int[n])["accuracy"] - accuracy_score(y_test, p)) < 1e-12
    names = list(sys_test)
    policy_n, argmax_n, thr_n, kw_n = names
    pairs = [(policy_n, argmax_n), (policy_n, kw_n)]
    rng = np.random.default_rng(SEED)
    draw, templates_per_intent = cluster_sampler([r["template_id"] for r in test], y_test, rng)
    boot_test, boot_test_d = bootstrap(coder, y_int, preds_int, draw, args.boot, pairs)

    # ---- 2. calibration ----
    rel_test, ece_test, brier_test = calibration(proba_test, model.classes_, y_test)
    X_train = [r["text"] for r in train]
    y_train = np.array([r["intent"] for r in train])
    groups = [r["template_id"] for r in train]
    gkf = GroupKFold(n_splits=5)
    splits = list(gkf.split(X_train, y_train, groups))
    cv_proba = cross_val_predict(T.build_pipeline().set_params(tfidf__analyzer=analyzer, clf__C=cfg["C"]),
                                 X_train, y_train, groups=groups, cv=gkf, method="predict_proba")
    rel_cv, ece_cv, brier_cv = calibration(cv_proba, model.classes_, y_train)
    conf_test = confident_precision(proba_test, model.classes_, y_test, cfg["threshold"])
    conf_cv = confident_precision(cv_proba, model.classes_, y_train, cfg["threshold"])
    # bootstrap CI for precision-when-confident on test (same template resampling)
    classes = np.asarray(model.classes_)
    correct_t = classes[proba_test.argmax(axis=1)] == np.asarray(y_test)
    confident_t = proba_test.max(axis=1) >= cfg["threshold"]
    rng_c = np.random.default_rng(SEED + 1)
    draw_c, _ = cluster_sampler([r["template_id"] for r in test], y_test, rng_c)
    prec_samples, ece_samples = [], []
    for _ in range(args.boot):
        idx = draw_c()
        m = confident_t[idx]
        prec_samples.append(correct_t[idx][m].mean() if m.any() else np.nan)
        ece_samples.append(calibration(proba_test[idx], classes, np.asarray(y_test)[idx])[1])
    prec_ci = np.nanpercentile(prec_samples, [2.5, 97.5])
    ece_ci = np.percentile(ece_samples, [2.5, 97.5])
    k_c = list(classes).index("complaint")
    pc_true = proba_test[np.asarray(y_test) == "complaint", k_c]
    pc_other = proba_test[np.asarray(y_test) != "complaint", k_c]

    # ---- 3. ablation ----
    ablation = []
    for name, fn in ABLATION:
        at_c = grouped_cv_scores(X_train, y_train, groups, fn, cfg["C"], splits)
        best = None
        for C in C_GRID:
            s = at_c if C == cfg["C"] else grouped_cv_scores(X_train, y_train, groups, fn, C, splits)
            if best is None or s.mean() > best[1].mean():
                best = (C, s)
        test_f1 = f1_score(y_test, fit(train, fn, cfg["C"]).predict(X_test), labels=labels, average="macro",
                           zero_division=0)
        ablation.append((name, at_c, best, test_f1))
        print(f"ablation {name:<50} CV@C={cfg['C']} {at_c.mean():.3f}±{at_c.std(ddof=1):.3f}  "
              f"best C={best[0]} {best[1].mean():.3f}  test {test_f1:.3f}")

    # ---- 4. learning curve ----
    intents_of_group = {r["template_id"]: r["intent"] for r in train}
    lc = {}
    for name, fn in (ABLATION[2], ABLATION[0]):
        lc[name] = learning_curve(X_train, y_train, groups, intents_of_group, fn, cfg["C"], splits, FRACTIONS,
                                  LC_REPEATS, SEED)
        print(f"learning curve {name}: " + ", ".join(f"{f:.0%} {v[0]:.3f}" for f, v in lc[name].items()))

    # ---- 5. challenge set ----
    exact, dup, near = overlap_check(challenge, train + test)
    assert not exact, f"challenge rows duplicate train/test rows after normalisation: {exact}"
    assert not dup, f"duplicate rows inside the challenge set: {dup}"
    X_ch, y_ch, proba_ch, sys_ch, rule_ch = evaluate_set(coder, model, rules, challenge, cfg)
    y_ch_int = coder.encode(y_ch)
    boot_ch, boot_ch_d = bootstrap(coder, y_ch_int, {n: coder.encode(p) for n, p in sys_ch.items()},
                                   row_sampler(y_ch, np.random.default_rng(SEED + 2)), args.boot, pairs)
    recall_ch = {n: per_class_recall(y_ch, p, labels) for n, p in sys_ch.items()}
    n_ch_complaints = sum(t == "complaint" for t in y_ch)
    kw_hits_complaints = sum(t == "complaint" and "complaint" in rule_hits(x) for x, t in zip(X_ch, y_ch))
    rel_ch, ece_ch, brier_ch = calibration(proba_ch, classes, y_ch)
    conf_ch = confident_precision(proba_ch, classes, y_ch, cfg["threshold"])
    missed = []
    for i, (x, t) in enumerate(zip(X_ch, y_ch)):
        if t != "complaint":
            continue
        row = {n: sys_ch[n][i] for n in names}
        if any(v != "complaint" for v in row.values()):
            missed.append((float(proba_ch[i, k_c]), x, row))
    missed.sort(key=lambda m: (m[2][policy_n] == "complaint", -m[0]))
    tau_rescued = sum(t == "complaint" and pol == "complaint" and am != "complaint" and r != "complaint"
                      for t, pol, am, r in zip(y_ch, sys_ch[policy_n], sys_ch[argmax_n], rule_ch))
    missed_pc = [m[0] for m in missed if m[2][policy_n] != "complaint"] or [float("nan")]
    missed_med, missed_rng = float(np.median(missed_pc)), (min(missed_pc), max(missed_pc))
    false_alarms = [(x, t) for x, t, p in zip(X_ch, y_ch, sys_ch[policy_n]) if p == "complaint" and t != "complaint"]

    # ---- write report ----
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    md = [
        "# Phase 2b: statistical analysis of the deployed classifier",
        "",
        f"_Generated by `python ml/analysis.py` on {stamp}. Seeds fixed (SEED = {SEED}); {args.boot} bootstrap "
        "resamples. Re-running gives identical numbers._",
        "",
        f"Model analysed: the deployed configuration from `server/src/classifier/model.json` (trained "
        f"{cfg['trained_at']}): `{cfg['analyzer']}` features, C = {cfg['C']}, confidence threshold "
        f"{cfg['threshold']}, τ_c = {cfg['tau_c']}. It was refit here on the same {len(train)} training rows; the "
        f"refit reproduces the {parity_n} parity-fixture probabilities to within {parity_diff:.1e} (max absolute "
        "difference), so these are the deployed model's numbers. Nothing in this report was used to choose "
        "anything: the test set and the challenge set are only scored, and sections 3-4 use training data only.",
        "",
        "> **Leakage reminder.** The keyword rules were written after seeing every synthetic template, test "
        "templates included. The keyword baseline, the server policy and the `word_hybrid` model (which uses "
        "rule hits as features) are therefore optimistic on the synthetic test set. Section 3 measures how much "
        "the model leans on those rules; section 5 tests them on phrasings the rules were not written for.",
        "",
        "## 1. 95% bootstrap confidence intervals (synthetic test set)",
        "",
        f"Test set: {len(test)} rows from {sum(templates_per_intent.values())} templates "
        f"({', '.join(f'{k} {v}' for k, v in sorted(templates_per_intent.items()))}). Each template contributes "
        "up to 10 near-identical rows, so rows are **not independent**: a row-level bootstrap would treat 380 "
        "correlated rows as 380 independent observations and give intervals that are too narrow. Here each "
        f"resample draws **whole templates** with replacement, stratified by intent (each intent keeps its number "
        f"of templates, so every resample contains complaints), {args.boot} resamples, percentile intervals. The "
        "effective sample size is closer to the number of templates than to the number of rows.",
        "",
        "| System | Accuracy | Macro-F1 | Complaint recall |",
        "|---|---|---|---|",
        *[f"| {n} | {ci_cell(boot_test[n]['accuracy'])} | {ci_cell(boot_test[n]['macro_f1'])} | "
          f"{ci_cell(boot_test[n]['complaint_recall'])} |" for n in names],
        "",
        "Paired differences (same resamples for both systems):",
        "",
        "| Difference | Accuracy | Macro-F1 | Complaint recall |",
        "|---|---|---|---|",
        *[f"| {a} − {b} | {dpp(d['accuracy'])} | {dpp(d['macro_f1'])} | {dpp(d['complaint_recall'])} |"
          for (a, b), d in boot_test_d.items()],
        "",
        f"Reading: complaint recall rests on only {templates_per_intent.get('complaint')} test complaint templates, "
        "so its interval is very wide: whether a template happens to contain a keyword decides most of it. "
        "An interval that includes 0 for a paired difference means this test set cannot distinguish the two "
        "systems on that metric.",
        "",
        "## 2. Calibration of the model's probabilities",
        "",
        "Top-label reliability: messages are binned by the model's highest probability (its \"confidence\"); "
        "a calibrated model is right in about that share of cases. ECE = Σ_b (n_b / N) · |accuracy_b − "
        "confidence_b|. Brier score = mean over messages of Σ_k (p_k − y_k)², range 0 (perfect) to 2; a model "
        f"that always outputs the uniform distribution over {len(labels)} classes scores {1 - 1 / len(labels):.3f}.",
        "",
        "| Confidence bin | Test n | Test mean confidence | Test accuracy | CV-train n | CV-train mean confidence | CV-train accuracy |",
        "|---|---|---|---|---|---|---|",
    ]
    for (lo, hi, n, c, a, _), (_, _, n2, c2, a2, _) in zip(rel_test, rel_cv):
        md.append(f"| [{lo:.1f}, {hi:.1f}) | {n} | {pct(c) if n else '·'} | {pct(a) if n else '·'} | {n2} | "
                  f"{pct(c2) if n2 else '·'} | {pct(a2) if n2 else '·'} |")
    md += [
        "",
        "(The last bin includes 1.0.)",
        "",
        "| | Test | Grouped-CV train | Challenge set |",
        "|---|---|---|---|",
        f"| ECE (10 bins) | {ece_test:.3f} (95% template-bootstrap CI {ece_ci[0]:.3f}–{ece_ci[1]:.3f}) | {ece_cv:.3f} | {ece_ch:.3f} |",
        f"| Brier score | {brier_test:.3f} | {brier_cv:.3f} | {brier_ch:.3f} |",
        f"| Messages with confidence ≥ {cfg['threshold']} | {conf_test[0]} of {len(test)} | {conf_cv[0]} of {len(train)} | {conf_ch[0]} of {len(challenge)} |",
        f"| Precision on those | {pct(conf_test[1])} (95% CI {pct(prec_ci[0])}–{pct(prec_ci[1])}) | {pct(conf_cv[1])} | {pct(conf_ch[1])} |",
        f"| Mean confidence on those | {pct(conf_test[2])} | {pct(conf_cv[2])} | {pct(conf_ch[2])} |",
        "",
        f"P(complaint) on test: mean {pc_true.mean():.3f} for true complaints (n = {len(pc_true)}), "
        f"{pc_other.mean():.3f} for other messages (n = {len(pc_other)}).",
        "",
    ]
    under = (conf_test[1] > conf_test[2])
    under_all = all(a > c for lo, _, n, c, a, _ in rel_test if n and lo >= 0.2)
    md += [
        f"**Does \"confident\" (top probability ≥ {cfg['threshold']}) hold?** The threshold was chosen as the lowest "
        f"value giving ≥ {T.TARGET_PRECISION:.0%} precision on grouped-CV training predictions "
        f"({pct(conf_cv[1])} there). On the unseen test templates the precision of confident answers is "
        f"{pct(conf_test[1])} (CI {pct(prec_ci[0])}–{pct(prec_ci[1])}) and on the challenge set {pct(conf_ch[1])}. "
        + ("The test interval includes 90%, so the test set is consistent with the target, but cannot confirm it. "
           if prec_ci[0] <= T.TARGET_PRECISION <= prec_ci[1] else
           ("The whole test interval is below 90%: the target does not transfer to new templates. "
            if prec_ci[1] < T.TARGET_PRECISION else "The whole test interval is above 90%. "))
        + "Note that 0.3 is a *low* probability: the threshold works as a ranking cut-off, not as a statement "
        "that the model is 30% sure. The model is "
        + ("**under-confident** on its confident answers (accuracy above mean confidence"
           + (" in every populated test bin from 0.2 upwards). " if under_all else " on average; not in every bin). ")
           + "A plausible cause, not tested here, is that class-balanced, "
           "L2-regularised logistic regression over 11 classes spreads probability mass across classes. "
           if under else "**over-confident** on its confident answers (accuracy below mean confidence). ")
        + "The probabilities should therefore not be shown to agents as literal percentages.",
        "",
        "## 3. Ablation: how much does the model rely on the leaked keyword rules? (grouped 5-fold CV, TRAIN only)",
        "",
        f"Same pipeline (TF-IDF, sublinear tf, min_df = 2, class-balanced logistic regression), same 5 template-grouped "
        f"folds. \"CV at C = {cfg['C']}\" uses the deployed C. \"Best C\" picks C from {C_GRID} on the same folds, so it "
        "is slightly optimistic. Fold macro-F1 is averaged over the intents present in the fold (the `f1_macro` scorer "
        "train.py used for selection; 2 of the 5 template folds lack one intent). The last column scores each variant once on the test set (C = deployed), for "
        "reference only; it was not used to choose anything. Mean ± sd over the 5 folds; with 5 folds the sd "
        "understates the true uncertainty.",
        "",
        f"| Features | CV macro-F1 at C = {cfg['C']} | Best C | CV macro-F1 at best C | Test macro-F1 (C = {cfg['C']}) |",
        "|---|---|---|---|---|",
        *[f"| {n} | {100 * s.mean():.1f} ± {100 * s.std(ddof=1):.1f} | {b[0]} | {100 * b[1].mean():.1f} ± "
          f"{100 * b[1].std(ddof=1):.1f} | {100 * t:.1f} |" for n, s, b, t in ablation],
        "",
    ]
    word_cv, rule_cv, both_cv = (ablation[i][1].mean() for i in range(3))
    md += [
        f"Reading: the rule features alone reach {100 * rule_cv:.1f}% CV macro-F1 and words alone {100 * word_cv:.1f}%; "
        f"together {100 * both_cv:.1f}%. Removing the rule features costs {100 * (both_cv - word_cv):.1f} points of CV "
        "macro-F1. Because the rules were written after seeing all templates, the rule-feature columns (and "
        "therefore the deployed model's score) are leaked even inside grouped CV; the word-only row is the "
        "closest thing to a leak-free estimate of what this model learns from data."
        + (f" The rule features alone score **higher** than the deployed combination, in CV ({100 * rule_cv:.1f}% vs "
           f"{100 * both_cv:.1f}%) and on test ({100 * ablation[1][3]:.1f}% vs {100 * ablation[2][3]:.1f}%): on these "
           "synthetic templates the word features add little beyond the rules, and the deployed model's performance "
           "is essentially the leaked rules' performance."
           if rule_cv > both_cv and ablation[1][3] > ablation[2][3] else ""),
        "",
        "## 4. Learning curve (grouped 5-fold CV, TRAIN only)",
        "",
        f"For each of the 5 folds, the training part is subsampled to a share of its TEMPLATES (stratified by intent, "
        f"at least one template per intent; {LC_REPEATS} random draws per fold, seeded) and the model (C = "
        f"{cfg['C']}) is scored on the full held-out fold. Mean ± sd over folds × draws.",
        "",
        "| Share of training templates | " + " | ".join(f"{n} macro-F1" for n in lc) + " | Mean templates | Mean rows |",
        "|---|" + "---|" * (len(lc) + 2),
    ]
    first = list(lc)[0]
    for f in FRACTIONS:
        cells = " | ".join(f"{100 * lc[n][f][0]:.1f} ± {100 * lc[n][f][1]:.1f}" for n in lc)
        md.append(f"| {f:.0%} | {cells} | {lc[first][f][2]:.0f} | {lc[first][f][3]:.0f} |")
    gains = {n: lc[n][1.0][0] - lc[n][0.8][0] for n in lc}
    md += [
        "",
        "Reading: " + "; ".join(f"for {n}, going from 80% to 100% of the templates changes CV macro-F1 by "
                                f"{100 * g:+.1f} points" for n, g in gains.items())
        + (". Both curves are still rising at 100% (gain > 1 point over the last 20%). "
           if all(g > 0.01 for g in gains.values()) else ". ")
        + "A curve still rising at 100% suggests that more *new templates* (new phrasings, not more rows of the "
        "same templates) would still help; a flat curve suggests the bottleneck is elsewhere (feature "
        "representation, label noise, or data that is unlike the test phrasings). Only new phrasings count: "
        "adding rows from existing templates adds near-duplicates.",
        "",
        "## 5. Challenge set (developer-written stress test)",
        "",
        f"`ml/data/challenge.csv`: {len(challenge)} messages ({', '.join(f'{l} {sum(t == l for t in y_ch)}' for l in labels)}). "
        "Written by the developer **after seeing the model's known failure modes**, to stress it with typos, "
        "Hinglish in Latin script, emojis, very short messages, multi-intent messages (labelled by the primary "
        "intent per `ml/LABELS.md`) and complaints phrased without the complaint keywords. It is used only for "
        "evaluation, never for training or tuning, and is a **stress test, not an unbiased estimate** of real-world "
        "accuracy: the author chose hard cases deliberately, and labelled them alone (no agreement check).",
        "",
        f"Hygiene: 0 rows match a train/test row after the model's normalisation (lowercase, digits → 0, repeated "
        f"letters squashed, word tokens only, ?/! ignored; `corrections.norm_key`); 0 duplicates inside the set. Highest token-Jaccard similarity to any "
        f"train/test row: {near[0][0]:.2f} ({sum(s >= 0.5 for s, _, _ in near)} rows at ≥ 0.50: "
        + "; ".join(f"\"{esc(c)}\" vs \"{esc(r)}\" ({s:.2f})" for s, c, r in near if s >= 0.5) + "). These are short "
        "messages that share one or two common words with a training/test row, not reused templates. "
        f"{kw_hits_complaints} of {n_ch_complaints} challenge complaints match a complaint keyword.",
        "",
        "Bootstrap intervals here resample rows (stratified by intent), because each row was written separately; "
        "they still ignore that one person wrote them all.",
        "",
        "| System | Accuracy | Macro-F1 | Complaint recall |",
        "|---|---|---|---|",
        *[f"| {n} | {ci_cell(boot_ch[n]['accuracy'])} | {ci_cell(boot_ch[n]['macro_f1'])} | "
          f"{ci_cell(boot_ch[n]['complaint_recall'])} |" for n in names],
        "",
        "| Difference | Accuracy | Macro-F1 | Complaint recall |",
        "|---|---|---|---|",
        *[f"| {a} − {b} | {dpp(d['accuracy'])} | {dpp(d['macro_f1'])} | {dpp(d['complaint_recall'])} |"
          for (a, b), d in boot_ch_d.items()],
        "",
        "Per-class recall on the challenge set:",
        "",
        "| Intent | n | " + " | ".join(names) + " |",
        "|---|---|" + "---|" * len(names),
        *[f"| {l} | {recall_ch[policy_n][l][1]} | " + " | ".join(pct(recall_ch[n][l][0]) for n in names) + " |"
          for l in labels],
        "",
        f"Server policy on the challenge set: {sum(p == 'complaint' for p in sys_ch[policy_n])} messages labelled "
        f"complaint, of which {len(false_alarms)} are not complaints"
        + (": " + "; ".join(f"\"{esc(x)}\" ({t})" for x, t in false_alarms) if false_alarms else "") + ".",
        "",
        f"### Every challenge complaint that at least one system got wrong ({len(missed)} of {n_ch_complaints})",
        "",
        "Complaints missed: " + ", ".join(f"{n} {sum(p != 'complaint' for p, t in zip(sys_ch[n], y_ch) if t == 'complaint')}"
                                         for n in names) + f" (of {n_ch_complaints}). The keyword baseline's 0 recall is "
        "by construction: every challenge complaint was written to avoid the complaint keywords, so this tests the "
        "known failure mode, not the rules' typical recall. The τ_c step (P(complaint) ≥ "
        f"{cfg['tau_c']} while the model's top class is something else and no complaint keyword matched) rescued "
        f"{tau_rescued} of them.",
        "",
        "Sorted: missed by the server policy first, then by P(complaint). `unclassified` = sent to human review "
        "without a label.",
        "",
        "| P(complaint) | Message | " + " | ".join(names) + " |",
        "|---|---|" + "---|" * len(names),
        *[f"| {p:.2f} | {esc(x)} | " + " | ".join(("✓" if row[n] == "complaint" else row[n]) for n in names) + " |"
          for p, x, row in missed],
        "",
        "## What this adds up to",
        "",
        "- The synthetic test numbers come with wide intervals once template correlation is respected; complaint "
        "recall in particular is decided by a handful of templates.",
        "- Most of the deployed model's macro-F1 comes from the hand-written rule features (section 3), which were "
        "written with knowledge of all templates; the leak-free word-only model is much weaker.",
        f"- On phrasings written to avoid the rules (section 5) everything drops (server policy macro-F1 "
        f"{pct(boot_ch[policy_n]['macro_f1'][0])} vs {pct(boot_test[policy_n]['macro_f1'][0])} on synthetic test) and "
        f"complaint recall falls to {pct(boot_ch[policy_n]['complaint_recall'][0])}. The complaints the policy misses "
        f"have median P(complaint) {missed_med:.2f} (range {missed_rng[0]:.2f}–{missed_rng[1]:.2f}; a uniform guess is "
        f"1/{len(labels)} ≈ {1 / len(labels):.2f}), so no complaint threshold can reach "
        "them without flagging a large share of all messages; this needs new training phrasings (or a model that "
        "generalises across synonyms), not threshold tuning.",
        "- The decisive next step is unchanged: real, anonymised, double-labelled DMs, and retraining from agent "
        "corrections (`python ml/train.py --corrections <csv>`).",
        "",
    ]
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text("\n".join(md), encoding="utf-8")

    for label, boot in (("TEST", boot_test), ("CHALLENGE", boot_ch)):
        for n in names:
            print(f"{label:<9} {n:<55} acc {ci_cell(boot[n]['accuracy'])}  macroF1 {ci_cell(boot[n]['macro_f1'])}  "
                  f"complaint-recall {ci_cell(boot[n]['complaint_recall'])}")
    print(f"calibration test: ECE {ece_test:.3f}, Brier {brier_test:.3f}; parity max diff {parity_diff:.1e}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
