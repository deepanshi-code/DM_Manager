"""Merge/dedupe logic for `python ml/train.py --corrections`. No network, no model training.
Run:  python -m unittest discover -s ml/tests      (all texts are invented)"""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from corrections import merge_corrections, norm_key, read_corrections  # noqa: E402

HEADER = ["id", "text", "intent", "predicted", "confidence", "source", "corrected", "sent_at"]
TRAIN = [
    {"text": "price kya hai", "intent": "price", "template_id": "price:00"},
    {"text": "hello", "intent": "greeting", "template_id": "greeting:00"},
]
TEST = [{"text": "Packaging was opened when it arrived", "intent": "complaint", "template_id": "complaint:16"}]
CHALLENGE = [{"text": "zip doesnt work at all", "intent": "complaint", "source": "developer-written challenge set"}]


def export_row(i, text, corrected, predicted="greeting"):
    """A row as the server writes it: intent = corrected ?? predicted."""
    return {"id": str(i), "text": text, "intent": corrected or predicted, "predicted": predicted,
            "confidence": "0.2", "source": "model", "corrected": corrected, "sent_at": "2026-12-01T10:00:00.000Z"}


ROWS = [
    export_row(1, "PACKAGING WAS OPENED WHEN IT ARRIVED!!", "complaint"),   # test text -> dropped
    export_row(2, "Zip doesnt work at all", "complaint"),                   # challenge text -> dropped
    export_row(3, "Price kya hai??", "price"),                              # train duplicate, same label
    export_row(4, "helloooo", "follow_up"),                                 # NOT a duplicate: squashes to "helloo", not "hello"
    export_row(5, "HELLO", "follow_up"),                                    # train duplicate, conflicting label
    export_row(6, "kurta came with a stain", ""),                           # never corrected -> skipped
    export_row(7, "this is unacceptable", "angry"),                         # unknown label -> skipped
    export_row(8, "the print came out blurry", "complaint"),                # new
    export_row(9, "THE PRINT CAME OUT BLURRY!!", "complaint"),              # duplicate inside file
    export_row(10, "can i wash it at home", "size"),                        # conflicting copies...
    export_row(11, "can i wash it at home?", "price"),                      # ...both dropped
    export_row(12, "'-- not what i paid for", "complaint"),                 # CSV-injection guard removed
    export_row(13, "   ", "complaint"),                                     # empty text
]


def write_csv(path, rows, header=HEADER):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(rows)


class MergeCorrectionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "corrections.csv"
        write_csv(self.path, ROWS)
        self.merged, self.stats = merge_corrections(TRAIN, TEST, read_corrections(self.path), CHALLENGE)
        self.added = self.merged[len(TRAIN):]

    def tearDown(self):
        self.tmp.cleanup()

    def test_normalisation_matches_model_view(self):
        self.assertEqual(norm_key("PRICE kya hai??"), norm_key("price kya hai"))
        self.assertEqual(norm_key("order 12345"), norm_key("order 99"))  # digits -> 0, as the model sees them
        self.assertNotEqual(norm_key("😍"), norm_key("🙏"))              # emoji-only texts are not merged

    def test_train_kept_and_only_new_rows_appended(self):
        self.assertEqual(self.merged[:len(TRAIN)], TRAIN)
        self.assertEqual([(r["text"], r["intent"]) for r in self.added], [
            ("helloooo", "follow_up"),              # "helloo" is a different token from "hello"
            ("the print came out blurry", "complaint"),
            ("-- not what i paid for", "complaint"),
        ])
        self.assertTrue(all(r["template_id"].startswith("correction:") for r in self.added))
        self.assertEqual(len({r["template_id"] for r in self.added}), len(self.added), "one CV group per row")
        self.assertEqual(self.stats["added"], 3)

    def test_eval_sets_never_enter_training_and_are_not_modified(self):
        eval_keys = {norm_key(r["text"]) for r in TEST + CHALLENGE}
        self.assertFalse(eval_keys & {norm_key(r["text"]) for r in self.added})
        self.assertEqual(self.stats["in_test"], 1)
        self.assertEqual(self.stats["in_challenge"], 1)
        self.assertEqual(len(TEST), 1)
        self.assertEqual(TEST[0]["text"], "Packaging was opened when it arrived")

    def test_train_duplicates_and_conflicts(self):
        self.assertEqual(self.stats["duplicate_of_train"], 2)
        self.assertEqual(self.stats["conflicts_with_train"],
                         [{"text": "HELLO", "correction": "follow_up", "train": "greeting"}])

    def test_skips_and_in_file_duplicates(self):
        self.assertEqual(self.stats["not_corrected"], 1)
        self.assertEqual(self.stats["invalid_label"], 1)
        self.assertEqual(self.stats["empty_text"], 1)
        self.assertEqual(self.stats["duplicate_in_corrections"], 1)
        self.assertEqual(self.stats["conflicting_corrections"],
                         [{"text": "can i wash it at home", "labels": ["price", "size"]}])
        self.assertEqual(self.stats["input_rows"], len(ROWS))

    def test_plain_text_intent_csv_uses_intent_column(self):
        path = Path(self.tmp.name) / "plain.csv"
        write_csv(path, [{"text": "lining kat gayi hai", "intent": "complaint"}], header=["text", "intent"])
        merged, stats = merge_corrections(TRAIN, TEST, read_corrections(path))
        self.assertEqual(merged[-1]["intent"], "complaint")
        self.assertEqual(stats["added"], 1)


if __name__ == "__main__":
    unittest.main()
