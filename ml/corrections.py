"""Merge agent label corrections (exported by the server) into the TRAINING data.

    python ml/train.py --corrections corrections.csv            # report only (ml/reports/)
    python ml/train.py --corrections corrections.csv --export   # also overwrite model.json + parity fixture

Input: the CSV from GET /api/labels.csv?corrected=1 (server/src/services/conversations.js,
exportLabelsCsv), columns  id,text,intent,predicted,confidence,source,corrected,sent_at.
Anonymise it first (ml/anonymize.py): it contains customer text.

Rules (each one is counted in the returned stats, so the report shows what was dropped):
  - label = `corrected` when the file has that column (rows with an empty `corrected` are the model's
    own predictions, never human labels, so they are skipped); a plain text,intent CSV uses `intent`.
  - labels outside the 11 known intents are skipped.
  - a leading apostrophe added by the server's CSV formula-injection guard ('=, '+, '-, '@) is removed.
  - texts are compared after the model's own normalisation (lowercase, digits -> 0, repeats squashed,
    word tokens only, ?/! ignored), so "PRICE??" and "price" count as the same message.
  - a correction matching a TEST or CHALLENGE text is dropped: corrections never enter, or leak into,
    an evaluation set.
  - a correction matching a TRAIN text is dropped (duplicate); if its label differs from the train
    label it is also listed as a conflict, and the existing train label is kept.
  - duplicates inside the corrections file: the first is kept; if copies disagree on the label, all
    copies are dropped (an agent disagreement is not a training label).
Each kept row becomes its own CV group (template_id "correction:<id>").

This module only uses the standard library + features.py, so its unit test needs no sklearn model.
"""
import csv
from pathlib import Path

from features import tokens

INTENTS = ("availability", "cod_shipping", "collab", "complaint", "follow_up", "greeting",
           "order_status", "price", "return_exchange", "size", "spam")


def norm_key(text: str) -> str:
    """Duplicate key: the words and numbers the classifier sees (lowercase, digits -> 0, repeated letters
    squashed), ignoring ?/! runs, so "PRICE kya hai??" == "price kya hai". Messages with no words keep
    their ?/! tokens ("?" vs "??"), and messages with no tokens at all (emoji only) fall back to the
    stripped lowercase text, so two different emoji-only messages are not merged."""
    toks = tokens(text)
    words = [t for t in toks if t[0] not in "?!"]
    if words:
        return " ".join(words)
    return "<punct>" + " ".join(toks) if toks else "<raw>" + text.strip().lower()


def _unguard(text: str) -> str:
    # server csvCell(): strings starting with = + - @ tab CR get a leading ' (spreadsheet injection guard)
    if len(text) >= 2 and text[0] == "'" and text[1] in "=+-@\t\r":
        return text[1:]
    return text


def read_corrections(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def merge_corrections(train_rows, test_rows, correction_rows, extra_eval_rows=(), labels=INTENTS):
    """Return (merged_train_rows, stats). train/test rows are dicts with text,intent,template_id.
    test_rows and extra_eval_rows (e.g. the challenge set) are only read, never modified."""
    labels = set(labels)
    stats = {"input_rows": len(correction_rows), "not_corrected": 0, "invalid_label": 0, "empty_text": 0,
             "in_test": 0, "in_challenge": 0, "duplicate_of_train": 0, "conflicts_with_train": [],
             "duplicate_in_corrections": 0, "conflicting_corrections": [], "added": 0}
    has_corrected = bool(correction_rows) and "corrected" in correction_rows[0]
    test_keys = {norm_key(r["text"]) for r in test_rows}
    eval_keys = {norm_key(r["text"]) for r in extra_eval_rows}
    train_label = {}
    for r in train_rows:
        train_label.setdefault(norm_key(r["text"]), r["intent"])

    candidates = {}  # key -> list of (row index, text, label, id)
    order = []
    for i, r in enumerate(correction_rows):
        label = (r.get("corrected") if has_corrected else r.get("intent")) or ""
        label = label.strip()
        if has_corrected and not label:
            stats["not_corrected"] += 1
            continue
        if label not in labels:
            stats["invalid_label"] += 1
            continue
        text = _unguard(r.get("text") or "")
        if not text.strip():
            stats["empty_text"] += 1
            continue
        key = norm_key(text)
        if key in test_keys:
            stats["in_test"] += 1
            continue
        if key in eval_keys:
            stats["in_challenge"] += 1
            continue
        if key in train_label:
            stats["duplicate_of_train"] += 1
            if train_label[key] != label:
                stats["conflicts_with_train"].append({"text": text, "correction": label, "train": train_label[key]})
            continue
        if key not in candidates:
            candidates[key] = []
            order.append(key)
        candidates[key].append((i, text, label, (r.get("id") or str(i)).strip()))

    added = []
    for key in order:
        copies = candidates[key]
        if len({c[2] for c in copies}) > 1:
            stats["conflicting_corrections"].append({"text": copies[0][1], "labels": sorted({c[2] for c in copies})})
            continue
        stats["duplicate_in_corrections"] += len(copies) - 1
        _, text, label, rid = copies[0]
        added.append({"text": text, "intent": label, "template_id": f"correction:{rid}"})
    stats["added"] = len(added)
    return list(train_rows) + added, stats
