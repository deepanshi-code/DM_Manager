"""Export the embedding intent classifier for the Node server (Gate A).

    pip install -r ml/requirements-embeddings.txt
    python ml/export_embedding.py

What it does
  1. Downloads (pinned revision, into the git-ignored ml/.cache/huggingface) the int8 ONNX file that the
     model's own Hugging Face repo publishes (onnx/model_quint8_avx2.onnx, dynamic quantisation made by the
     sentence-transformers maintainers) plus the tokenizer files. Nothing is converted or uploaded by us:
     the Render build downloads exactly these files (server/scripts/fetch-model.js) and checks their SHA-256.
  2. Embeds every train / test / challenge text with that int8 model through onnxruntime, ONE TEXT AT A
     TIME (as the server does: dynamic int8 quantisation scales activations per tensor, so padding inside a
     batch would change the result), with sentence-transformers' pooling: mean over non-padding tokens,
     then L2 normalisation, max_seq_length 128.
  3. Gate A, part 1: cosine similarity int8 vs the original PyTorch model (sentence-transformers), mean / min.
     The other official int8 file (model_qint8_avx512_vnni.onnx) is measured too, for comparison only.
  4. Retrains the logistic-regression head on the int8 embeddings with exactly the procedure of
     ml/embedding_baseline.py (C, confidence threshold and tau_c chosen on TRAIN only with template-grouped
     5-fold CV) and reports test + challenge metrics. The same procedure on fp32 PyTorch embeddings is
     re-run here as the reference. Gate A, part 2: server policy (+ tau_c) challenge macro-F1 within 3 points
     of the fp32 baseline (63.0%) and test macro-F1 within 2 points of 78.2%.
  5. Writes server/src/classifier/embedding_head.json (head + model id, revision, file hashes, pooling)
     and server/test/fixtures/embedding_parity.json (first 8 embedding dims, probabilities and policy
     decisions for ~60 texts), plus ml/reports/embedding_deploy.md.
"""
import hashlib
import json
import os
import platform
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import numpy as np  # noqa: E402

from embedding_baseline import (  # noqa: E402  (same selection procedure, read-only reuse)
    C_GRID, MODEL_ID, SEED, choose_tau_c, choose_threshold, grouped_cv, make_clf, metrics,
)
from train import UNCLASSIFIED, apply_threshold, keyword_predict, load, load_rules, policy_decide  # noqa: E402

REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"  # main of the HF repo when this was written
ONNX_FILE = "onnx/model_quint8_avx2.onnx"
ALT_ONNX_FILE = "onnx/model_qint8_avx512_vnni.onnx"  # compared only
TOKENIZER_FILES = ["tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "config.json"]
MAX_SEQ_LENGTH = 128  # sentence_bert_config.json of the model
DATA = ROOT / "data"
SERVER = ROOT.parent / "server"
HEAD_OUT = SERVER / "src" / "classifier" / "embedding_head.json"
PARITY_OUT = SERVER / "test" / "fixtures" / "embedding_parity.json"
REPORT = ROOT / "reports" / "embedding_deploy.md"

# fp32 reference numbers from ml/reports/embedding_baseline.md ("Server policy + tau_c with Embedding LR").
FP32_REF = {"test_macro_f1": 0.782, "challenge_macro_f1": 0.630}
GATE_COSINE_MEAN = 0.98
GATE_TEST_POINTS = 0.02
GATE_CHALLENGE_POINTS = 0.03


def pct(x):
    return f"{100 * x:.1f}%"


def pct2(x):
    return f"{100 * x:.2f}%"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(filename: str) -> Path:
    from huggingface_hub import hf_hub_download
    return Path(hf_hub_download(MODEL_ID, filename, revision=REVISION))


def mean_pool_normalise(last_hidden, mask):
    """sentence-transformers Pooling(mean) + Normalize: sum(h * m) / max(sum(m), 1e-9), then x / max(||x||, 1e-12)."""
    m = mask[..., None].astype(np.float32)
    summed = (last_hidden * m).sum(axis=1)
    counts = np.clip(m.sum(axis=1), 1e-9, None)
    emb = summed / counts
    norm = np.linalg.norm(emb, axis=1, keepdims=True)
    return emb / np.clip(norm, 1e-12, None)


class OnnxEmbedder:
    def __init__(self, onnx_path: Path, tokenizer):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1  # deterministic, and what the server uses on a 0.1-CPU free instance
        so.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(onnx_path), so, providers=["CPUExecutionProvider"])
        self.tok = tokenizer
        self.inputs = {i.name for i in self.session.get_inputs()}

    def embed_one(self, text: str) -> np.ndarray:
        enc = self.tok([text], truncation=True, max_length=MAX_SEQ_LENGTH, return_tensors="np")
        feed = {"input_ids": enc["input_ids"].astype(np.int64),
                "attention_mask": enc["attention_mask"].astype(np.int64)}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(feed["input_ids"])
        (hidden,) = self.session.run(["last_hidden_state"], feed)
        return mean_pool_normalise(hidden, feed["attention_mask"])[0]

    def embed(self, texts):
        return np.stack([self.embed_one(t) for t in texts]).astype(np.float64)


def fit_head(E_train, y_train, groups, labels):
    classes = np.array(labels)
    cv = {}
    for C in C_GRID:
        scores, oof = grouped_cv("embedding", C, [""] * len(y_train), E_train, y_train, groups, labels)
        cv[C] = {"mean": float(np.mean(scores)), "sd": float(np.std(scores, ddof=1)), "oof": oof}
    best_C = max(cv, key=lambda C: (round(cv[C]["mean"], 10), -C))
    threshold, thr_table = choose_threshold(cv[best_C]["oof"], y_train, classes)
    tau_c = choose_tau_c(cv[best_C]["oof"], y_train, classes)
    clf = make_clf(best_C).fit(E_train, y_train)
    assert list(clf.classes_) == labels
    return {"clf": clf, "C": best_C, "cv": cv, "threshold": threshold, "thr_table": thr_table, "tau_c": tau_c}


def evaluate(head, E, texts, y, rules, labels):
    classes = np.array(labels)
    P = head["clf"].predict_proba(E)
    hits = [keyword_predict(rules, t) for t in texts]
    alone = list(classes[P.argmax(1)])
    thr = apply_threshold(P, classes, head["threshold"])
    pol = [policy_decide(r, classes, head["threshold"], h)[0] for r, h in zip(P, hits)]
    pol_c = [policy_decide(r, classes, head["threshold"], h, head["tau_c"])[0] for r, h in zip(P, hits)]
    return {name: metrics(y, pred, labels) for name, pred in
            (("alone", alone), ("thr", thr), ("policy", pol), ("policy_c", pol_c))}


def main():
    np.random.seed(SEED)
    t_start = time.time()
    train, test = load(DATA / "synthetic_train.csv"), load(DATA / "synthetic_test.csv")
    challenge = load(DATA / "challenge.csv")
    X_train, X_test, X_ch = ([r["text"] for r in d] for d in (train, test, challenge))
    y_train = np.array([r["intent"] for r in train])
    y_test = [r["intent"] for r in test]
    y_ch = [r["intent"] for r in challenge]
    groups = [r["template_id"] for r in train]
    labels = sorted(set(y_train))
    rules = load_rules()

    # ---------- pinned files ----------
    files = {f: fetch(f) for f in [ONNX_FILE] + TOKENIZER_FILES}
    hashes = {f: {"sha256": sha256(p), "bytes": p.stat().st_size} for f, p in files.items()}
    alt_path = fetch(ALT_ONNX_FILE)
    tok_dir = files["tokenizer.json"].parent

    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(str(tok_dir))

    # ---------- fp32 reference (original PyTorch model) ----------
    import torch
    from sentence_transformers import SentenceTransformer
    torch.manual_seed(SEED)
    st = SentenceTransformer(MODEL_ID, device="cpu", revision=REVISION)
    assert st.max_seq_length == MAX_SEQ_LENGTH, st.max_seq_length

    def st_embed(texts):
        return st.encode(texts, batch_size=32, normalize_embeddings=True, convert_to_numpy=True,
                         show_progress_bar=False).astype(np.float64)

    ref = {"train": st_embed(X_train), "test": st_embed(X_test), "challenge": st_embed(X_ch)}

    # ---------- int8 ONNX ----------
    emb = OnnxEmbedder(files[ONNX_FILE], tokenizer)
    t0 = time.time()
    q = {"train": emb.embed(X_train), "test": emb.embed(X_test), "challenge": emb.embed(X_ch)}
    per_msg_ms = 1000 * (time.time() - t0) / sum(len(v) for v in q.values())
    alt = OnnxEmbedder(alt_path, tokenizer)
    q_alt = {k: alt.embed(t) for k, t in (("train", X_train), ("test", X_test), ("challenge", X_ch))}
    del alt

    def cos_stats(a, b):
        c = (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1))
        return {"mean": float(c.mean()), "min": float(c.min()), "n": len(c)}

    cos = {k: cos_stats(q[k], ref[k]) for k in q}
    all_q = np.vstack([q[k] for k in ("train", "test", "challenge")])
    all_r = np.vstack([ref[k] for k in ("train", "test", "challenge")])
    cos["all"] = cos_stats(all_q, all_r)
    cos_alt = cos_stats(np.vstack([q_alt[k] for k in ("train", "test", "challenge")]), all_r)
    norms = np.linalg.norm(all_q, axis=1)

    # ---------- heads: fp32 reference and int8 ----------
    head32 = fit_head(ref["train"], y_train, groups, labels)
    head8 = fit_head(q["train"], y_train, groups, labels)
    res = {}
    for name, head, E in (("fp32", head32, ref), ("int8", head8, q)):
        res[name] = {"test": evaluate(head, E["test"], X_test, y_test, rules, labels),
                     "challenge": evaluate(head, E["challenge"], X_ch, y_ch, rules, labels)}

    t_mf1 = res["int8"]["test"]["policy_c"]["macro_f1"]
    c_mf1 = res["int8"]["challenge"]["policy_c"]["macro_f1"]
    gate = {
        "cosine_mean": cos["all"]["mean"], "cosine_min": cos["all"]["min"],
        "cosine_pass": cos["all"]["mean"] >= GATE_COSINE_MEAN,
        "test_policy_macro_f1": t_mf1, "challenge_policy_macro_f1": c_mf1,
        # Strict comparison on the unrounded values: no rounding in either direction.
        "test_pass": t_mf1 >= FP32_REF["test_macro_f1"] - GATE_TEST_POINTS,
        "challenge_pass": c_mf1 >= FP32_REF["challenge_macro_f1"] - GATE_CHALLENGE_POINTS,
    }
    gate["pass"] = gate["cosine_pass"] and gate["test_pass"] and gate["challenge_pass"]

    # ---------- export head ----------
    clf = head8["clf"]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def short(m):
        return {k: round(float(m[k]), 4) for k in ("accuracy", "macro_f1", "coverage", "complaint_precision",
                                                     "complaint_recall")}
    head_json = {
        "format": "embedding-logreg-v1",
        "trained_at": now,
        "model": {"id": MODEL_ID, "revision": REVISION, "onnx_file": ONNX_FILE,
                  "files": {f: hashes[f] for f in [ONNX_FILE] + TOKENIZER_FILES},
                  "max_seq_length": MAX_SEQ_LENGTH, "pooling": "mean", "normalize": True, "dim": int(clf.coef_.shape[1])},
        "classes": [str(c) for c in clf.classes_],
        "coef": [[round(float(v), 8) for v in row] for row in clf.coef_],
        "intercept": [round(float(v), 8) for v in clf.intercept_],
        "threshold": float(head8["threshold"]),
        "complaint_threshold": float(head8["tau_c"]),
        "hyperparameters": {"C": head8["C"], "class_weight": "balanced", "solver": "lbfgs"},
        "test_metrics": short(res["int8"]["test"]["policy_c"]),
        "challenge_metrics": short(res["int8"]["challenge"]["policy_c"]),
        "gate_a": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in gate.items()},
        "generated_by": "ml/export_embedding.py",
    }
    HEAD_OUT.write_text(json.dumps(head_json, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------- parity fixture: ~60 texts, int8 embeddings computed by THIS onnxruntime session ----------
    long_text = ("hi, I ordered the blue kurta last week and the size is wrong and the colour is also different "
                 "from the photo, can you please exchange it or give a refund, I am really upset ") * 4
    parity_texts = X_test[:25] + X_ch[:25] + [
        "", "😍😍", "PRICE???", "order 12345 kab aayega bhai", "सर ??", "कुर्ता का दाम क्या है?",
        "kurta का price?", "hello\nprice?", "éxl", long_text]
    classes = np.array(head_json["classes"])
    samples = []
    for t in parity_texts:
        e = emb.embed_one(t).astype(np.float64)
        p = clf.predict_proba(e[None, :])[0]
        rule = keyword_predict(rules, t)
        intent, source, low = policy_decide(p, classes, head8["threshold"], rule, head8["tau_c"])
        samples.append({"text": t, "rule": None if rule == UNCLASSIFIED else rule,
                        "tokens": int(len(tokenizer([t], truncation=True, max_length=MAX_SEQ_LENGTH)["input_ids"][0])),
                        "emb8": [round(float(v), 7) for v in e[:8]],
                        "proba": [round(float(v), 7) for v in p],
                        "policy": {"intent": str(intent), "source": source, "lowConfidence": bool(low)}})
    PARITY_OUT.write_text(json.dumps({
        "model": {"id": MODEL_ID, "revision": REVISION, "onnx_file": ONNX_FILE,
                  "sha256": hashes[ONNX_FILE]["sha256"]},
        "classes": head_json["classes"], "threshold": head_json["threshold"],
        "complaint_threshold": head_json["complaint_threshold"], "samples": samples,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------- report ----------
    import onnxruntime
    import transformers
    import sentence_transformers
    import sklearn
    runtime = time.time() - t_start

    def row(name, m):
        missed, _, _, total = m["complaint_counts"]
        return (f"| {name} | {pct(m['accuracy'])} | {pct(m['macro_f1'])} | {pct(m['coverage'])} | "
                f"{pct(m['complaint_precision'])} | {pct(m['complaint_recall'])} | {missed} of {total} |")

    head_tbl = ["| Approach | Accuracy | Macro-F1 | Coverage | Complaint precision | Complaint recall | Complaints missed |",
                "|---|---|---|---|---|---|---|"]
    names = {"alone": "model alone (argmax)", "thr": "model, threshold", "policy": "server policy",
             "policy_c": "**server policy + τ_c (what the server runs)**"}
    md = [
        "# Deploying the embedding classifier: int8 ONNX check (Gate A)",
        "",
        f"_Generated by `ml/export_embedding.py` on {now} (runtime {runtime:.0f} s). Synthetic data: "
        f"{len(train)} train / {len(test)} test / {len(challenge)} challenge rows._",
        "",
        "```bash",
        "pip install -r ml/requirements-embeddings.txt",
        "python ml/export_embedding.py",
        "```",
        "",
        "## Model file",
        "",
        f"Nothing was converted by us. The model's own Hugging Face repo (`{MODEL_ID}`, revision `{REVISION}`) "
        f"publishes dynamically quantised int8 ONNX exports. Used: `{ONNX_FILE}` "
        f"({hashes[ONNX_FILE]['bytes'] / 2**20:.1f} MB, SHA-256 `{hashes[ONNX_FILE]['sha256']}`), chosen over "
        f"`{ALT_ONNX_FILE}` because unsigned-activation AVX2 kernels run on any x86-64 server CPU, while the "
        "signed variant targets AVX-512 VNNI. Pooling is implemented by us exactly like sentence-transformers "
        f"(mean over non-padding tokens, L2 normalisation, max {MAX_SEQ_LENGTH} tokens). Each text is embedded "
        "alone (batch 1), as in the server: dynamic quantisation scales activations per tensor, so padding "
        "in a batch would change the int8 result.",
        "",
        "## Gate A, part 1: int8 vs original PyTorch embeddings (cosine similarity)",
        "",
        "| Split | n | Mean | Min |",
        "|---|---|---|---|",
        *[f"| {k} | {v['n']} | {v['mean']:.4f} | {v['min']:.4f} |" for k, v in cos.items()],
        "",
        f"For comparison, `{ALT_ONNX_FILE}` on this machine (AVX2, no AVX-512): mean {cos_alt['mean']:.4f}, "
        f"min {cos_alt['min']:.4f}. int8 embedding norms after our normalisation: {norms.min():.6f}-{norms.max():.6f}. "
        f"Gate: mean ≥ {GATE_COSINE_MEAN} → **{'PASS' if gate['cosine_pass'] else 'FAIL'}**.",
        "",
        "## Gate A, part 2: head retrained on int8 embeddings",
        "",
        "Same procedure as `ml/embedding_baseline.py`: C, confidence threshold and τ_c chosen on TRAIN only with "
        "template-grouped 5-fold CV. The fp32 rows re-run the same code on PyTorch embeddings as a reference.",
        "",
        "| C | fp32 grouped-CV macro-F1 | int8 grouped-CV macro-F1 |",
        "|---|---|---|",
        *[f"| {C:g} | {pct(head32['cv'][C]['mean'])} ± {pct(head32['cv'][C]['sd'])}"
          f"{' ← chosen' if C == head32['C'] else ''} | {pct(head8['cv'][C]['mean'])} ± {pct(head8['cv'][C]['sd'])}"
          f"{' ← chosen' if C == head8['C'] else ''} |" for C in C_GRID],
        "",
        f"- fp32: C {head32['C']}, threshold {head32['threshold']}, τ_c {head32['tau_c']}.",
        f"- int8: C {head8['C']}, threshold {head8['threshold']}, τ_c {head8['tau_c']} (exported).",
        "",
    ]
    for split, n in (("test", len(test)), ("challenge", len(challenge))):
        md += [f"### {split.capitalize()} set ({n} rows)", "", *head_tbl]
        for prec in ("fp32", "int8"):
            for k in ("alone", "thr", "policy", "policy_c"):
                md.append(row(f"{prec}: {names[k]}", res[prec][split][k]))
        md.append("")
    md += [
        "## Verdict",
        "",
        f"- Cosine: mean {cos['all']['mean']:.4f} (min {cos['all']['min']:.4f}) vs gate ≥ {GATE_COSINE_MEAN}: "
        f"**{'PASS' if gate['cosine_pass'] else 'FAIL'}**.",
        f"- Test, server policy + τ_c macro-F1: {pct2(t_mf1)} vs fp32 baseline {pct(FP32_REF['test_macro_f1'])} "
        f"(gate: ≥ {pct2(FP32_REF['test_macro_f1'] - GATE_TEST_POINTS)}): **{'PASS' if gate['test_pass'] else 'FAIL'}**.",
        f"- Challenge, server policy + τ_c macro-F1: {pct2(c_mf1)} vs fp32 baseline "
        f"{pct(FP32_REF['challenge_macro_f1'])} (gate: ≥ {pct2(FP32_REF['challenge_macro_f1'] - GATE_CHALLENGE_POINTS)}): "
        f"**{'PASS' if gate['challenge_pass'] else 'FAIL'}**. (Shown with two decimals because the one-decimal "
        "tables round it to the gate value.)",
        f"- **Gate A: {'PASS' if gate['pass'] else 'FAIL'}.** Caveats as in embedding_baseline.md: synthetic, "
        "one-author data; the challenge set is small (27 complaints) and the server-policy rows use the leaked "
        "keyword rules.",
        "",
        f"Single-thread int8 embedding time in Python (onnxruntime, batch 1): {per_msg_ms:.1f} ms per message "
        "averaged over all texts (Gate B measures the Node server itself).",
        "",
        "## Environment",
        "",
        f"{platform.platform()}, Python {platform.python_version()}, onnxruntime {onnxruntime.__version__}, "
        f"transformers {transformers.__version__}, sentence-transformers {sentence_transformers.__version__}, "
        f"torch {torch.__version__}, scikit-learn {sklearn.__version__}, numpy {np.__version__}.",
        "",
    ]
    REPORT.write_text("\n".join(md), encoding="utf-8")

    print("cosine", {k: (round(v["mean"], 5), round(v["min"], 5)) for k, v in cos.items()},
          "alt", (round(cos_alt["mean"], 5), round(cos_alt["min"], 5)))
    for prec, head in (("fp32", head32), ("int8", head8)):
        print(prec, "C", head["C"], "thr", head["threshold"], "tau_c", head["tau_c"],
              "cv", {C: pct(head["cv"][C]["mean"]) for C in C_GRID})
        for split in ("test", "challenge"):
            for k, m in res[prec][split].items():
                print(f"  {split:<9} {k:<8} acc {pct(m['accuracy'])} mF1 {pct(m['macro_f1'])} "
                      f"cov {pct(m['coverage'])} cP {pct(m['complaint_precision'])} cR {pct(m['complaint_recall'])} "
                      f"counts {m['complaint_counts']}")
    print("gate", gate)
    print(f"python int8 per msg {per_msg_ms:.1f} ms; hashes {hashes}")
    print(f"wrote {HEAD_OUT}, {PARITY_OUT}, {REPORT}")


if __name__ == "__main__":
    main()
