"""Summarise seller-survey responses into findings.md.

Usage: python docs/validation/summarise.py docs/validation/responses.csv [-o findings.md]

Multi-select answers (q5_tools, q7_how_found) are separated by ';'.
q10_ranking is the letters a-f in ranked order (most useful first).
The evidence thresholds are the ones fixed in README.md before collection.
"""
import argparse
import csv
import statistics
import sys
from collections import Counter
from pathlib import Path

HIGH_VOLUME = {"100-499", "100–499", "500+"}
MISSES = {"sometimes", "often"}
FEATURES = {
    "a": "Sorted by longest wait",
    "b": "Overdue alert",
    "c": "Automatic tags",
    "d": "Saved replies",
    "e": "Assign to teammate",
    "f": "Reply-time reports",
}
SINGLE = ["q2_daily_dms", "q3_people", "q4_order_share", "q6_missed", "q8_reply_time", "q11_would_try"]
MULTI = ["q5_tools", "q7_how_found"]


def norm(v):
    return (v or "").strip().lower()


def pct(k, n):
    return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "0/0"


def table(title, counter, n):
    lines = [f"### {title}", "", "| Answer | Responses |", "|---|---|"]
    for ans, k in counter.most_common():
        lines.append(f"| {ans or '(blank)'} | {pct(k, n)} |")
    return lines + [""]


def borda(rankings):
    """Higher score = ranked more useful. Invalid rankings are skipped and counted."""
    scores, skipped = Counter(), 0
    for r in rankings:
        r = norm(r)
        if sorted(r) != sorted(FEATURES):
            skipped += 1
            continue
        for pos, letter in enumerate(r):
            scores[letter] += len(FEATURES) - pos
    return scores, skipped


def summarise(rows):
    n = len(rows)
    out = ["# Seller survey findings", "",
           f"Responses: {n}. Self-selected sample; report the recruitment channel alongside these figures.", ""]
    out.append("## Answers")
    out.append("")
    for col in SINGLE:
        out += table(col, Counter(norm(r.get(col)) for r in rows), n)
    for col in MULTI:
        c = Counter(t for r in rows for t in (x.strip().lower() for x in (r.get(col) or "").split(";")) if t)
        out += table(f"{col} (multi-select; shares of respondents)", c, n)

    imp = [int(r["q9_importance"]) for r in rows if norm(r.get("q9_importance")) in {"1", "2", "3", "4", "5"}]
    if imp:
        out += [f"### q9_importance", "",
                f"Median {statistics.median(imp)} on 1-5 (n = {len(imp)}); "
                f"rated 4 or 5: {pct(sum(i >= 4 for i in imp), len(imp))}.", ""]

    scores, skipped = borda(r.get("q10_ranking") for r in rows)
    out += ["### q10 feature ranking (Borda score: 6 points for first place … 1 for last)", "",
            "| Feature | Score |", "|---|---|"]
    out += [f"| {FEATURES[k]} | {v} |" for k, v in scores.most_common()]
    out += ["", f"Invalid or blank rankings skipped: {skipped}.", ""]

    hv = [r for r in rows if norm(r.get("q2_daily_dms")) in HIGH_VOLUME]
    out += ["## Evidence checks (thresholds fixed in README.md before collection)", ""]
    if not hv:
        out += ["No high-volume (100+ DMs/day) sellers responded, so the checks cannot be made.", ""]
        return "\n".join(out)
    miss = [r for r in hv if norm(r.get("q6_missed")) in MISSES]
    imp_hv = [r for r in hv if norm(r.get("q9_importance")) in {"4", "5"}]
    tool_users = [r for r in hv if any(t in norm(r.get("q5_tools")) for t in ("business suite", "helpdesk", "crm"))]
    tool_miss = [r for r in tool_users if norm(r.get("q6_missed")) in MISSES]
    half = lambda k, m: m > 0 and k / m >= 0.5
    out += [
        f"- High-volume sellers: {len(hv)}.",
        f"- Miss or delay replies sometimes/often: {pct(len(miss), len(hv))} — "
        f"{'meets' if half(len(miss), len(hv)) else 'does not meet'} the ≥50% threshold.",
        f"- Rate the problem 4-5 in importance: {pct(len(imp_hv), len(hv))} — "
        f"{'meets' if half(len(imp_hv), len(hv)) else 'does not meet'} the ≥50% threshold.",
        f"- Of those using Meta Business Suite or a helpdesk/CRM ({len(tool_users)}), still missing replies: "
        f"{pct(len(tool_miss), len(tool_users)) if tool_users else 'n/a'}.",
        "",
    ]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("responses")
    ap.add_argument("-o", "--out")
    a = ap.parse_args(argv)
    src = Path(a.responses)
    with src.open(newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("id") or "").strip()]
    if not rows:
        print("No responses found.", file=sys.stderr)
        return 1
    out = Path(a.out) if a.out else src.with_name("findings.md")
    out.write_text(summarise(rows), encoding="utf-8")
    print(f"Wrote {out} ({len(rows)} responses)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
