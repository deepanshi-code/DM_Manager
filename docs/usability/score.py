"""Score a DM Manager usability study.

Usage: python docs/usability/score.py docs/usability/results.csv [-o summary.md]

Reads one row per participant (see results-template.csv), computes each
participant's SUS score (Brooke, 1996) and per-task success rates and times,
and writes a Markdown summary. Invalid rows are reported, not silently fixed.
"""
import argparse
import csv
import statistics
import sys
from pathlib import Path

TASKS = [f"T{i}" for i in range(1, 8)]
SUS_ITEMS = [f"sus{i}" for i in range(1, 11)]
OUTCOMES = {"S", "P", "F"}


def sus_score(answers):
    """Return the 0-100 SUS score for ten answers on a 1-5 scale."""
    if len(answers) != 10:
        raise ValueError("SUS needs exactly 10 answers")
    total = 0
    for i, a in enumerate(answers, start=1):
        if a not in (1, 2, 3, 4, 5):
            raise ValueError(f"item {i}: answer {a!r} is not 1-5")
        total += (a - 1) if i % 2 == 1 else (5 - a)
    return total * 2.5


def parse_row(row):
    """Validate one CSV row; return a dict or raise ValueError."""
    pid = (row.get("participant") or "").strip()
    if not pid:
        raise ValueError("missing participant id")
    tasks = {}
    for t in TASKS:
        outcome = (row.get(t) or "").strip().upper()
        if outcome not in OUTCOMES:
            raise ValueError(f"{t}: outcome must be S, P or F, got {outcome!r}")
        raw = (row.get(f"{t}_s") or "").strip()
        try:
            secs = float(raw)
        except ValueError:
            raise ValueError(f"{t}_s: time {raw!r} is not a number") from None
        if secs < 0:
            raise ValueError(f"{t}_s: negative time")
        tasks[t] = (outcome, secs)
    try:
        answers = [int((row.get(k) or "").strip()) for k in SUS_ITEMS]
    except ValueError:
        raise ValueError("SUS answers must be whole numbers 1-5") from None
    return {"id": pid, "background": (row.get("background") or "").strip(),
            "tasks": tasks, "sus": sus_score(answers)}


def summarise(people):
    lines = ["# Usability study results", ""]
    n = len(people)
    lines.append(f"Participants: {n}. With this sample size the results identify "
                 "usability problems; they are not statistically general.")
    lines += ["", "## Tasks", "",
              "| Task | Success (S) | Partial (P) | Failed (F) | Median time, successes (s) |",
              "|---|---|---|---|---|"]
    for t in TASKS:
        outs = [p["tasks"][t][0] for p in people]
        ok_times = [p["tasks"][t][1] for p in people if p["tasks"][t][0] == "S"]
        med = f"{statistics.median(ok_times):.0f}" if ok_times else "n/a"
        lines.append(f"| {t} | {outs.count('S')}/{n} | {outs.count('P')}/{n} | "
                     f"{outs.count('F')}/{n} | {med} |")
    scores = [p["sus"] for p in people]
    lines += ["", "## SUS", "", "| Participant | Background | SUS |", "|---|---|---|"]
    lines += [f"| {p['id']} | {p['background'] or '-'} | {p['sus']:.1f} |" for p in people]
    sd = f", SD {statistics.stdev(scores):.1f}" if n > 1 else ""
    lines += ["", f"Mean SUS {statistics.mean(scores):.1f}{sd}, "
                  f"range {min(scores):.1f}-{max(scores):.1f} (n = {n}).", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("results")
    ap.add_argument("-o", "--out", help="output Markdown (default: summary.md beside the CSV)")
    args = ap.parse_args(argv)
    src = Path(args.results)
    people, errors = [], []
    with src.open(newline="", encoding="utf-8-sig") as f:
        for line_no, row in enumerate(csv.DictReader(f), start=2):
            try:
                people.append(parse_row(row))
            except ValueError as e:
                errors.append(f"line {line_no}: {e}")
    if errors:
        print("Fix these rows first:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    if not people:
        print("No participant rows found.", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else src.with_name("summary.md")
    out.write_text(summarise(people), encoding="utf-8")
    print(f"Wrote {out} ({len(people)} participants)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
