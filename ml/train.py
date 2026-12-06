"""Train, evaluate and export the DM intent classifier.

    python ml/train.py                        # synthetic train/test
    python ml/train.py --real ml/data/real/labelled.csv   # also evaluate on real messages
    python ml/train.py --corrections corrections.csv      # add agent corrections to TRAIN, report before/after
                                                          # (writes ml/reports only; add --export to overwrite
                                                          #  model.json + parity fixture with the retrained model)

Steps
  1. Keyword baseline   : evaluate the hand-written rules (the number to beat).
  2. Model selection    : TF-IDF + logistic regression; choose C by GroupKFold
                          cross-validation on TRAIN only (groups = template), scored by macro-F1.
  3. Threshold          : choose the "unclassified" confidence cut-off from cross-validated
                          predictions on TRAIN (never from the test set: that would be leakage).
  3b. Complaint cut-off : choose tau_c (flag complaint when P(complaint) >= tau_c) on the same
                          cross-validated TRAIN predictions, by minimising a stated error cost.
  4. Test evaluation    : report everything once on the held-out test templates.
  5. Export            : model.json for the Node server + parity samples for the JS test.
"""
import argparse
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import GridSearchCV, GroupKFold, cross_val_predict
from sklearn.pipeline import Pipeline

from features import features, hybrid_features, preprocess, word_hybrid_features, compile_rule

ANALYZERS = {"ngram": features, "hybrid": hybrid_features, "word_hybrid": word_hybrid_features}
ANALYZER_NAME = {fn: name for name, fn in ANALYZERS.items()}

ROOT = Path(__file__).resolve().parent
SERVER_CLASSIFIER = ROOT.parent / "server" / "src" / "classifier"
REPORTS = ROOT / "reports"
UNCLASSIFIED = "unclassified"
TARGET_PRECISION = 0.90  # when the model is confident, it should be right at least this often

# Cost-aware complaint rule. A missed complaint loses URGENT priority (an angry customer waits);
# a false alarm costs an agent a few seconds to see it is not a complaint. We state the ratio as
# 5:1 (a product assumption, not measured) and pick tau_c to minimise
#     cost = MISSED_COMPLAINT_COST * (complaints missed) + 1 * (non-complaints flagged as complaint)
# on grouped-CV TRAIN probabilities of the MODEL ALONE (flag complaint iff P(complaint) >= tau_c).
# Ties go to the HIGHER tau_c (fewer false alarms for the same cost). The test set is never used.
#
# Why the model alone, not the full policy: the keyword rules were written after seeing the
# training templates, so in CV they already catch most training complaints and the tau_c step only
# gets to act on a few leftovers; simulated that way (first attempt, still shown in the report as a
# check) the cost is minimised by switching the step off. But tau_c exists for exactly the case where the rules fail
# (new phrasings, as in the test set and real DMs), so its value must be measured on the model's
# own ability to separate complaints, which grouped CV estimates without the rule bias.
MISSED_COMPLAINT_COST = 5.0
COMPLAINT_THRESHOLD_GRID = [round(0.05 + 0.01 * i, 2) for i in range(46)]  # 0.05 .. 0.50


def load(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------- keyword baseline (same semantics as server/src/classifier/keywords.js) ----------
FEATURE_DESCRIPTIONS = {
    "ngram": "word unigrams/bigrams + char 3-4-grams",
    "hybrid": "word unigrams/bigrams + char 3-4-grams + keyword-rule features",
    "word_hybrid": "word unigrams/bigrams + keyword-rule features, no char n-grams",
}


def load_rules():
    spec = json.loads((SERVER_CLASSIFIER / "keyword_rules.json").read_text(encoding="utf-8"))
    return [(r["intent"], [compile_rule(p) for p in r["patterns"]]) for r in spec["rules"]]


def keyword_predict(rules, text: str) -> str:
    t = preprocess(text)
    for intent, patterns in rules:
        if any(p.search(t) for p in patterns):
            return intent
    return UNCLASSIFIED


def policy_decide(proba_row, classes, threshold, rule_intent, complaint_threshold=None):
    """Mirror of classify() in server/src/classifier/index.js. Returns (intent, source, low_confidence).

    1. A matching complaint keyword always wins: a missed complaint is the costliest error (it loses
       URGENT priority), and a low-confidence model must not override clear words like "damaged".
    2. Cost-aware complaint rule: if P(complaint) >= complaint_threshold (tau_c), answer complaint even
       when another class is more probable. Flagged low_confidence when P(complaint) is below the
       general threshold, so the dashboard shows it as "unsure". None disables this step.
    3. The model, if its top probability >= threshold.
    4. The keyword rule, if one matches.
    5. The model's best guess, flagged low_confidence."""
    i = int(np.argmax(proba_row))
    if rule_intent == "complaint":
        return "complaint", "rules", False
    if complaint_threshold is not None:
        p_c = float(proba_row[list(classes).index("complaint")])
        if p_c >= complaint_threshold:
            return "complaint", "model", p_c < threshold
    if proba_row[i] >= threshold:
        return classes[i], "model", False
    if rule_intent != UNCLASSIFIED:
        return rule_intent, "rules", False
    return classes[i], "model", True


# ---------- helpers ----------
def build_pipeline() -> Pipeline:
    return Pipeline([
        ("tfidf", TfidfVectorizer(analyzer=features, sublinear_tf=True, min_df=2)),
        ("clf", LogisticRegression(max_iter=3000, class_weight="balanced")),
    ])


def apply_threshold(proba: np.ndarray, classes: np.ndarray, threshold: float) -> list[str]:
    best = proba.argmax(axis=1)
    conf = proba.max(axis=1)
    return [classes[i] if c >= threshold else UNCLASSIFIED for i, c in zip(best, conf)]


def complaint_counts(y_true, y_pred):
    """(missed complaints, false complaint alarms, complaints caught, true complaints)."""
    missed = sum(t == "complaint" and p != "complaint" for t, p in zip(y_true, y_pred))
    false_alarms = sum(t != "complaint" and p == "complaint" for t, p in zip(y_true, y_pred))
    caught = sum(t == p == "complaint" for t, p in zip(y_true, y_pred))
    return missed, false_alarms, caught, sum(t == "complaint" for t in y_true)


def coverage_and_precision(y_true, y_pred):
    covered = [(t, p) for t, p in zip(y_true, y_pred) if p != UNCLASSIFIED]
    coverage = len(covered) / len(y_true)
    precision = sum(t == p for t, p in covered) / len(covered) if covered else 0.0
    return coverage, precision


def summarise(name, y_true, y_pred, labels):
    coverage, precision = coverage_and_precision(y_true, y_pred)
    return {
        "name": name,
        "accuracy": accuracy_score(y_true, y_pred),           # unclassified counts as wrong
        "macro_f1": f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0),
        "coverage": coverage,                                  # share NOT sent to human review
        "precision_when_answered": precision,
        "complaint_recall": sum(t == p == "complaint" for t, p in zip(y_true, y_pred))
                            / max(1, sum(t == "complaint" for t in y_true)),
        "report": classification_report(y_true, y_pred, labels=labels, zero_division=0, output_dict=True),
    }


def fmt_pct(x):
    return f"{100 * x:.1f}%"


def markdown_confusion(y_true, y_pred, labels):
    cols = labels + [UNCLASSIFIED]
    cm = confusion_matrix(y_true, y_pred, labels=cols)
    short = {c: c[:6] for c in cols}
    lines = ["| true \\ predicted | " + " | ".join(short[c] for c in cols) + " |",
             "|---|" + "---|" * len(cols)]
    for i, label in enumerate(labels):
        cells = [f"**{v}**" if j == i else (str(v) if v else "·") for j, v in enumerate(cm[i])]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", default=ROOT / "data" / "synthetic_train.csv", type=Path)
    parser.add_argument("--test", default=ROOT / "data" / "synthetic_test.csv", type=Path)
    parser.add_argument("--real", type=Path, help="optional CSV (text,intent) of real, anonymised messages")
    parser.add_argument("--corrections", type=Path,
                        help="anonymised CSV from GET /api/labels.csv?corrected=1; merged into TRAIN only "
                             "(see ml/corrections.py). Without --export only ml/reports/corrections_retrain.md is written")
    parser.add_argument("--export", action="store_true",
                        help="with --corrections: also re-run the full pipeline on the merged training data and "
                             "overwrite model.json + the parity fixture (plain runs always export, as before)")
    args = parser.parse_args()

    train, test = load(args.train), load(args.test)
    data_source = "synthetic"
    if args.corrections:
        import analysis  # local import: analysis.py imports this module
        train, stats = analysis.corrections_report(args.corrections, train, test, export_requested=args.export)
        if not args.export:
            print("--export not given: model.json and the parity fixture were NOT changed.")
            return
        data_source = f"synthetic + {stats['added']} agent corrections"
    X_train = [r["text"] for r in train]
    y_train = np.array([r["intent"] for r in train])
    groups = [r["template_id"] for r in train]
    X_test = [r["text"] for r in test]
    y_test = [r["intent"] for r in test]
    labels = sorted(set(y_train))

    # 1. baseline
    rules = load_rules()
    base_pred = [keyword_predict(rules, t) for t in X_test]
    baseline = summarise("Keyword rules", y_test, base_pred, labels)

    # 2. model selection with grouped CV on train only
    cv = GroupKFold(n_splits=5)
    grid = {"tfidf__analyzer": list(ANALYZERS.values()), "clf__C": [0.3, 1, 3, 10, 30, 100]}
    search = GridSearchCV(build_pipeline(), grid, cv=cv, scoring="f1_macro", n_jobs=1)
    search.fit(X_train, y_train, groups=groups)
    best_c = search.best_params_["clf__C"]
    best_analyzer = ANALYZER_NAME[search.best_params_["tfidf__analyzer"]]

    # Best CV score per feature set, so the report can show both variants.
    variant_cv = {}
    for params, score in zip(search.cv_results_["params"], search.cv_results_["mean_test_score"]):
        name = ANALYZER_NAME[params["tfidf__analyzer"]]
        if score > variant_cv.get(name, (-1, None))[0]:
            variant_cv[name] = (score, params["clf__C"])

    # 3. threshold from cross-validated probabilities on train
    cv_proba = cross_val_predict(build_pipeline().set_params(**search.best_params_), X_train, y_train,
                                 groups=groups, cv=cv, method="predict_proba")
    classes = np.array(sorted(set(y_train)))
    threshold_table = []
    for t in [0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]:
        cov, prec = coverage_and_precision(list(y_train), apply_threshold(cv_proba, classes, t))
        threshold_table.append({"threshold": t, "coverage": cov, "precision": prec})
    meeting = [row for row in threshold_table if row["precision"] >= TARGET_PRECISION]
    threshold = meeting[0]["threshold"] if meeting else 0.5

    # 3b. complaint cut-off tau_c, from the same cross-validated TRAIN probabilities, minimising the
    # stated cost for the MODEL ALONE (see MISSED_COMPLAINT_COST for why the rules are left out).
    train_rules = [keyword_predict(rules, t) for t in X_train]
    y_train_list = list(y_train)
    p_complaint_cv = cv_proba[:, list(classes).index("complaint")]
    rule_complaints_cv = sum(t == r == "complaint" for t, r in zip(y_train_list, train_rules))

    def cv_model_row(tau_c):
        pred = ["complaint" if p >= tau_c else "other" for p in p_complaint_cv]
        missed, false_alarms, caught, total = complaint_counts(y_train_list, pred)
        return {"tau_c": tau_c, "missed": missed, "false_alarms": false_alarms,
                "cost": MISSED_COMPLAINT_COST * missed + false_alarms,
                "recall": caught / max(1, total), "precision": caught / max(1, caught + false_alarms)}

    model_tau_table = [cv_model_row(t) for t in COMPLAINT_THRESHOLD_GRID]
    best_cost = min(r["cost"] for r in model_tau_table)
    complaint_threshold = max(r["tau_c"] for r in model_tau_table if r["cost"] == best_cost)

    # Check (not used for selection): the same cost for the whole server policy, keyword rules
    # included, on the CV predictions. Biased towards "off" because the rules fit the train templates.
    def cv_policy_row(tau_c):
        pred = [policy_decide(row, classes, threshold, r, tau_c)[0] for row, r in zip(cv_proba, train_rules)]
        missed, false_alarms, caught, total = complaint_counts(y_train_list, pred)
        return {
            "tau_c": tau_c, "missed": missed, "false_alarms": false_alarms,
            "cost": MISSED_COMPLAINT_COST * missed + false_alarms,
            "recall": caught / max(1, total),
            "precision": caught / max(1, caught + false_alarms),
            "accuracy": accuracy_score(y_train_list, pred),
            "macro_f1": f1_score(y_train_list, pred, labels=labels, average="macro", zero_division=0),
        }

    tau_off = cv_policy_row(None)
    tau_table = [cv_policy_row(t) for t in COMPLAINT_THRESHOLD_GRID]

    # 4. test evaluation (done once)
    model = search.best_estimator_
    proba = model.predict_proba(X_test)
    model_classes = model.classes_
    pred_raw = list(model_classes[proba.argmax(axis=1)])
    pred_thr = apply_threshold(proba, model_classes, threshold)
    ml_raw = summarise(f"Model [{best_analyzer}] (always answers)", y_test, pred_raw, labels)
    ml_thr = summarise(f"Model [{best_analyzer}] (threshold {threshold})", y_test, pred_thr, labels)

    # The policy the server actually runs (see server/src/classifier/index.js: decide()).
    policy_pred = [
        policy_decide(row, model_classes, threshold, keyword_predict(rules, text))[0]
        for row, text in zip(proba, X_test)
    ]
    policy = summarise("Server policy before tau_c: complaint keyword -> model if confident -> rules -> model guess",
                       y_test, policy_pred, labels)
    policy_c_pred = [
        policy_decide(row, model_classes, threshold, keyword_predict(rules, text), complaint_threshold)[0]
        for row, text in zip(proba, X_test)
    ]
    policy_c = summarise(f"**Server policy (current): complaint keyword -> P(complaint) >= {complaint_threshold} "
                         "-> model if confident -> rules -> model guess**", y_test, policy_c_pred, labels)

    # For transparency, also test the feature sets that were NOT selected.
    other_rows = []
    for name, (_, c) in variant_cv.items():
        if name == best_analyzer:
            continue
        other = build_pipeline().set_params(tfidf__analyzer=ANALYZERS[name], clf__C=c).fit(X_train, y_train)
        other_rows.append(summarise(f"Model [{name}] (always answers, not selected)", y_test,
                                    list(other.predict(X_test)), labels))

    errors = sorted(
        [(proba[i].max(), X_test[i], y_test[i], pred_raw[i]) for i in range(len(X_test)) if pred_raw[i] != y_test[i]],
        reverse=True,
    )

    real_results = None
    if args.real:
        real = load(args.real)
        Xr, yr = [r["text"] for r in real], [r["intent"] for r in real]
        pr = model.predict_proba(Xr)
        real_results = [
            summarise("Keyword rules (real)", yr, [keyword_predict(rules, t) for t in Xr], labels),
            summarise(f"TF-IDF + LogReg, threshold {threshold} (real)", yr, apply_threshold(pr, model_classes, threshold), labels),
            summarise("Server policy (real)", yr,
                      [policy_decide(row, model_classes, threshold, keyword_predict(rules, t), complaint_threshold)[0]
                       for row, t in zip(pr, Xr)],
                      labels),
        ]

    # 5. export for the Node server
    vec: TfidfVectorizer = model.named_steps["tfidf"]
    clf: LogisticRegression = model.named_steps["clf"]
    vocab = sorted(vec.vocabulary_.items(), key=lambda kv: kv[1])
    trained_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    export = {
        "format": "tfidf-logreg-v1",
        "trained_at": trained_at,
        "sklearn_version": sklearn.__version__,
        "data": {"train_rows": len(train), "test_rows": len(test), "source": data_source},
        "analyzer": best_analyzer,
        "hyperparameters": {"C": best_c, "sublinear_tf": True, "min_df": 2, "class_weight": "balanced"},
        "threshold": threshold,
        # Flag complaint when P(complaint) >= this, even if another class is more probable.
        # null = step disabled. Chosen on grouped-CV TRAIN predictions (see the report).
        "complaint_threshold": complaint_threshold,
        "complaint_cost_ratio": MISSED_COMPLAINT_COST,
        "classes": list(clf.classes_),
        "features": [f for f, _ in vocab],
        "idf": [round(float(x), 6) for x in vec.idf_],
        "coef": [[round(float(x), 6) for x in row] for row in clf.coef_],
        "intercept": [round(float(x), 6) for x in clf.intercept_],
        "test_metrics": {k: round(v, 4) for k, v in ml_thr.items() if isinstance(v, float)},
    }
    (SERVER_CLASSIFIER / "model.json").write_text(json.dumps(export, separators=(",", ":")), encoding="utf-8")

    # Parity samples: the JS test must reproduce these probabilities.
    # Also include messages (test first, then train) where the tau_c complaint step changes the
    # decision, so the JS test exercises that branch. Parity only checks Node == Python, so using
    # training texts here is fine.
    def tau_c_fires(row, text):
        r = keyword_predict(rules, text)
        return (policy_decide(row, model_classes, threshold, r, complaint_threshold)
                != policy_decide(row, model_classes, threshold, r, None))

    tau_c_texts = []
    for pool in (X_test, X_train):
        for row, text in zip(model.predict_proba(pool), pool):
            if len(tau_c_texts) < 15 and text not in tau_c_texts and tau_c_fires(row, text):
                tau_c_texts.append(text)
    parity_texts = X_test[:60] + tau_c_texts + [
        "", "😍😍", "PRICE???", "hiiiii", "order 12345 kab aayega bhai",
        "सर ??", "भाई??", "éxl", "ping\n", "size xl\n", "kurta का price?", "hello\nprice?"]
    parity_proba = model.predict_proba(parity_texts)
    # Each sample also carries Python's full policy decision, so the JS test checks classify() end to
    # end (complaint keyword, tau_c step, threshold, rules), not only the probabilities.
    parity = []
    for t, row in zip(parity_texts, parity_proba):
        intent, source, low = policy_decide(row, model_classes, threshold, keyword_predict(rules, t), complaint_threshold)
        parity.append({"text": t, "proba": [round(float(p), 6) for p in row],
                       "policy": {"intent": intent, "source": source, "lowConfidence": bool(low)}})
    # Real messages may never reach every branch (e.g. the tau_c step), so also export policy cases on
    # constructed probability vectors: hand-made edge cases around both thresholds + seeded random ones.
    k_c = list(model_classes).index("complaint")
    n_cls = len(model_classes)
    other = (k_c + 1) % n_cls
    tau = complaint_threshold if complaint_threshold is not None else 0.2

    def make_row(p_c, p_other):
        rest = (1.0 - p_c - p_other) / (n_cls - 2)
        row = np.full(n_cls, rest)
        row[k_c], row[other] = p_c, p_other
        return row

    edge = [(tau + 0.05, 0.6), (tau, 0.6), (tau + 0.01, tau + 0.05), (tau - 0.02, 0.6), (tau - 0.02, 0.2),
            (threshold + 0.05, threshold + 0.1), (0.05, 0.2), (0.05, 0.6)]
    rule_options = [UNCLASSIFIED, "complaint", "price", "size"]
    policy_cases = [(make_row(pc, po), r) for pc, po in edge for r in rule_options]
    rng = np.random.default_rng(0)
    for _ in range(40):
        policy_cases.append((rng.dirichlet(np.full(n_cls, 0.5)), str(rng.choice(rule_options))))
    policy_fixture = []
    for row, r in policy_cases:
        row = np.round(row, 6)
        intent, source, low = policy_decide(row, model_classes, threshold, r, complaint_threshold)
        policy_fixture.append({"proba": [float(x) for x in row], "rule": None if r == UNCLASSIFIED else r,
                               "expected": {"intent": intent, "source": source, "lowConfidence": bool(low)}})

    (ROOT.parent / "server" / "test" / "fixtures").mkdir(exist_ok=True)
    (ROOT.parent / "server" / "test" / "fixtures" / "classifier_parity.json").write_text(
        json.dumps({"classes": list(clf.classes_), "threshold": threshold, "complaint_threshold": complaint_threshold,
                    "samples": parity, "policy_cases": policy_fixture}, ensure_ascii=False, indent=1),
        encoding="utf-8")

    # Report
    REPORTS.mkdir(exist_ok=True)
    rows = [baseline] + other_rows + [ml_raw, ml_thr, policy, policy_c] + (real_results or [])
    md = [
        "# Phase 2: intent classifier evaluation",
        "",
        f"_Generated by `ml/train.py` on {trained_at}. Data: {len(train)} train / {len(test)} test rows, "
        f"**synthetic**, split by template (test phrasings never seen in training)._",
        "",
        "> ⚠️ **Read before quoting any number.** (1) Synthetic data is cleaner than real DMs. "
        "(2) The keyword rules were written by someone who had seen *all* templates, including the test "
        "templates, so the keyword baseline and the hybrid model (which uses the rules as features) are "
        "**leaked and optimistic** on this test set. (3) The `ngram` model's grouped-CV score is the "
        "only leak-free estimate here. Use these results to compare approaches and find failure modes; "
        "report final performance on real, anonymised messages (`--real`).",
        "",
        "## Summary (test set)",
        "",
        "| Approach | Accuracy | Macro-F1 | Coverage | Precision when answered | Complaint recall |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        md.append(f"| {r['name']} | {fmt_pct(r['accuracy'])} | {fmt_pct(r['macro_f1'])} | {fmt_pct(r['coverage'])} | "
                  f"{fmt_pct(r['precision_when_answered'])} | {fmt_pct(r['complaint_recall'])} |")
    md += [
        "",
        "- **Coverage** = share of messages the system labels itself (the rest become `unclassified` → human review).",
        "- **Accuracy** counts `unclassified` as wrong, so it is lower than *precision when answered*.",
        "- **Complaint recall** is tracked separately because a missed complaint is the costliest error.",
        "",
        "## Model selection",
        "",
        "- Grouped 5-fold CV on train (groups = template), selecting feature set and C by macro-F1:",
        *[f"  - `{name}`: best C = {c}, CV macro-F1 {fmt_pct(score)}" for name, (score, c) in variant_cv.items()],
        f"- **Selected: `{best_analyzer}`, C = {best_c}.**",
        f"- Vocabulary: {len(vocab)} features ({FEATURE_DESCRIPTIONS[best_analyzer]}, min_df=2).",
        "",
        "## Confidence threshold (chosen on cross-validated TRAIN predictions)",
        "",
        "| Threshold | Coverage | Precision |",
        "|---|---|---|",
    ]
    for row in threshold_table:
        mark = " ← chosen" if row["threshold"] == threshold else ""
        md.append(f"| {row['threshold']} | {fmt_pct(row['coverage'])} | {fmt_pct(row['precision'])}{mark} |")
    md += [
        "",
        f"Rule: lowest threshold whose precision ≥ {fmt_pct(TARGET_PRECISION)}.",
        "",
        "## Complaint cut-off τ_c (chosen on cross-validated TRAIN predictions)",
        "",
        "New policy step (after the complaint keyword, before \"model if confident\"): if "
        "P(complaint) ≥ τ_c, label the message `complaint` (so it gets URGENT priority) even when another "
        "class is more probable. If P(complaint) is also below the general threshold the label is marked "
        "low-confidence, so the dashboard shows it as unsure.",
        "",
        f"Rule: minimise cost = {MISSED_COMPLAINT_COST:g} × (complaints missed) + 1 × (non-complaints flagged "
        f"as complaint), i.e. missing a complaint is assumed to cost {MISSED_COMPLAINT_COST:g}× a false alarm "
        "(a product assumption, not a measured number), for the **model alone** (flag iff P(complaint) ≥ τ_c) "
        "on the grouped 5-fold CV probabilities of the TRAIN set; ties go to the higher τ_c. "
        "The test set was not used. Grid: 0.05 to 0.50 in steps of 0.01 (selected rows shown).",
        "",
        f"CV train set: {sum(t == 'complaint' for t in y_train_list)} complaints out of {len(y_train_list)} rows.",
        "",
        "### Selection: model alone (CV, train)",
        "",
        "| τ_c | Complaints missed | False alarms | Cost | Complaint recall | Complaint precision |",
        "|---|---|---|---|---|---|",
    ]
    for r in model_tau_table:
        if round(r["tau_c"] * 100) % 5 and r["tau_c"] != complaint_threshold:
            continue
        mark = " ← chosen" if r["tau_c"] == complaint_threshold else ""
        md.append(f"| {r['tau_c']:.2f}{mark} | {r['missed']} | {r['false_alarms']} | {r['cost']:g} | "
                  f"{fmt_pct(r['recall'])} | {fmt_pct(r['precision'])} |")
    md += [
        "",
        "### Check, not used for selection: whole server policy, keyword rules included (CV, train)",
        "",
        "This was the first selection procedure tried. Simulated this way the cost is lowest with the step "
        f"switched off, because the keyword rules alone already match {rule_complaints_cv} of the "
        f"{sum(t == 'complaint' for t in y_train_list)} training complaints: the rules were written after "
        "seeing the training templates, so on train they look far better than on unseen phrasings (on the "
        "test set the rules recall about half of the complaints). τ_c is meant for messages the rules miss, so "
        "the leaked rules make this simulation biased towards \"off\". The procedure was switched to the "
        "model-only one above for that reason, before any test-set result with a non-off τ_c had been computed.",
        "",
        "| τ_c | Complaints missed | False alarms | Cost | Complaint recall | Complaint precision | Accuracy | Macro-F1 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    shown = [tau_off] + [r for r in tau_table
                         if round(r["tau_c"] * 100) % 5 == 0 or r["tau_c"] == complaint_threshold]
    for r in shown:
        name = "off" if r["tau_c"] is None else f"{r['tau_c']:.2f}"
        mark = " ← chosen" if r["tau_c"] == complaint_threshold else ""
        md.append(f"| {name}{mark} | {r['missed']} | {r['false_alarms']} | {r['cost']:g} | {fmt_pct(r['recall'])} | "
                  f"{fmt_pct(r['precision'])} | {fmt_pct(r['accuracy'])} | {fmt_pct(r['macro_f1'])} |")
    test_before = complaint_counts(y_test, policy_pred)
    test_after = complaint_counts(y_test, policy_c_pred)
    p_c_test = proba[:, list(model_classes).index("complaint")]
    tau_eff = complaint_threshold if complaint_threshold is not None else 1.01
    test_model_alone = complaint_counts(y_test, ["complaint" if p >= tau_eff else "other" for p in p_c_test])
    test_overlap = sum(y == "complaint" and p >= tau_eff and keyword_predict(rules, x) == "complaint"
                       for y, p, x in zip(y_test, p_c_test, X_test))
    missed_p = [p for y, p, pr in zip(y_test, p_c_test, policy_c_pred) if y == "complaint" and pr != "complaint"]
    missed_pc = (min(missed_p), max(missed_p)) if missed_p else (float("nan"), float("nan"))
    md += [
        "",
        f"**Chosen τ_c = {complaint_threshold}.**",
        "",
        "## Server policy before / after τ_c (test, reported once)",
        "",
        "| | Before (no τ_c) | After (τ_c = " + str(complaint_threshold) + ") |",
        "|---|---|---|",
        f"| Accuracy | {fmt_pct(policy['accuracy'])} | {fmt_pct(policy_c['accuracy'])} |",
        f"| Macro-F1 | {fmt_pct(policy['macro_f1'])} | {fmt_pct(policy_c['macro_f1'])} |",
        f"| Complaint precision | {fmt_pct(policy['report']['complaint']['precision'])} | "
        f"{fmt_pct(policy_c['report']['complaint']['precision'])} |",
        f"| Complaint recall | {fmt_pct(policy['report']['complaint']['recall'])} | "
        f"{fmt_pct(policy_c['report']['complaint']['recall'])} |",
        f"| Complaints missed (of {test_before[3]}) | {test_before[0]} | {test_after[0]} |",
        f"| Non-complaints flagged as complaint (of {len(y_test) - test_before[3]}) | {test_before[1]} | {test_after[1]} |",
        f"| Cost ({MISSED_COMPLAINT_COST:g} × missed + false alarms) | {MISSED_COMPLAINT_COST * test_before[0] + test_before[1]:g} | "
        f"{MISSED_COMPLAINT_COST * test_after[0] + test_after[1]:g} |",
        "",
        "Per-class precision / recall of the server policy (test):",
        "",
        "| Intent | Precision before | Recall before | Precision after | Recall after | Support |",
        "|---|---|---|---|---|---|",
    ]
    for label in labels:
        b, a = policy["report"][label], policy_c["report"][label]
        md.append(f"| {label} | {fmt_pct(b['precision'])} | {fmt_pct(b['recall'])} | {fmt_pct(a['precision'])} | "
                  f"{fmt_pct(a['recall'])} | {int(b['support'])} |")
    flagged = sorted(
        [(float(proba[i][list(model_classes).index("complaint")]), X_test[i], y_test[i])
         for i in range(len(X_test)) if policy_c_pred[i] == "complaint" and policy_pred[i] != "complaint"],
        reverse=True,
    )
    md += [
        "",
        f"Messages the τ_c step newly labels `complaint` (test, {len(flagged)} rows, top 25 by P(complaint)):",
        "",
        "| P(complaint) | Message | True |",
        "|---|---|---|",
        *[f"| {p:.2f} | {text.replace('|', '/')} | {true} |" for p, text, true in flagged[:25]],
        "",
        "Interpretation (test, computed, not used for selection): the τ_c step on its own (model alone, "
        f"flag iff P(complaint) ≥ {complaint_threshold}) catches {test_model_alone[2]} of {test_model_alone[3]} "
        f"test complaints with {test_model_alone[1]} false alarms; {test_overlap} of those complaints already "
        f"match a complaint keyword, so in the full policy the step changes {len(flagged)} test decisions. "
        + ("The overlap is expected: the selected model uses keyword-rule hits as features "
           f"(`{best_analyzer}`), so its P(complaint) is partly driven by the same leaked rules, and the "
           "\"model alone\" CV selection above is not fully rule-free either. "
           if best_analyzer != "ngram" else "") +
        f"The {test_after[0]} complaints still missed have P(complaint) between {missed_pc[0]:.2f} and "
        f"{missed_pc[1]:.2f} (a uniform guess over {len(labels)} classes is {1 / len(labels):.2f}): the model has "
        "no signal for these phrasings, and no τ_c could reach them without flagging a large share of all "
        "messages (see the CV rows for τ_c ≤ 0.10). The step is a safety net for phrasings the rules miss but the "
        "model half-recognises; this test set happens to contain none.",
        "",
        "Complaints the policy still misses (test), by P(complaint). Failure analysis only: nothing here "
        "was used to choose τ_c.",
        "",
        "| P(complaint) | Message | Predicted |",
        "|---|---|---|",
        *[f"| {p:.2f} | {text.replace('|', '/')} | {pred} |" for p, text, pred in sorted(
            [(float(proba[i][list(model_classes).index("complaint")]), X_test[i], policy_c_pred[i])
             for i in range(len(X_test)) if y_test[i] == "complaint" and policy_c_pred[i] != "complaint"],
            reverse=True)],
        "",
        "Caveats: these are synthetic, template-grouped test rows, not real-world accuracy. Complaint "
        "numbers still depend on the leaked keyword rules (step 1 of the policy). The 5:1 cost ratio is an "
        "assumption; with real labelled DMs, re-estimate it and re-run this selection.",
        "",
        "## Per-class results: model with threshold (test)",
        "",
        "| Intent | Precision | Recall | F1 | Support |",
        "|---|---|---|---|---|",
    ]
    for label in labels:
        s = ml_thr["report"][label]
        md.append(f"| {label} | {fmt_pct(s['precision'])} | {fmt_pct(s['recall'])} | {fmt_pct(s['f1-score'])} | {int(s['support'])} |")
    md += ["", "## Confusion matrix: model with threshold (test)", "", markdown_confusion(y_test, pred_thr, labels), "",
           "## Confident mistakes (error analysis)", "",
           "Wrong predictions sorted by model confidence. These show what the model has *learned wrongly*, "
           "which is more useful than the low-confidence ones.", "",
           "| Confidence | Message | True | Predicted |", "|---|---|---|---|"]
    for conf, text, true, pred in errors[:20]:
        md.append(f"| {conf:.2f} | {text.replace('|', '/')} | {true} | {pred} |")
    md.append("")
    (REPORTS / "phase2_evaluation.md").write_text("\n".join(md), encoding="utf-8")

    for r in rows:
        print(f"{r['name']:<42} acc {fmt_pct(r['accuracy']):>6}  macroF1 {fmt_pct(r['macro_f1']):>6}  "
              f"coverage {fmt_pct(r['coverage']):>6}  complaint-recall {fmt_pct(r['complaint_recall']):>6}")
    print(f"best C={best_c}, threshold={threshold}, complaint_threshold={complaint_threshold}, features={len(vocab)}")
    print(f"test complaints (missed, false alarms, caught, total): before {test_before} after {test_after}")
    print(f"wrote {SERVER_CLASSIFIER / 'model.json'} and {REPORTS / 'phase2_evaluation.md'}")


if __name__ == "__main__":
    main()
