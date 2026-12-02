# Problem-validation kit

The need for DM Manager was first described by one seller. This kit tests whether the problem is common among other small businesses that sell through Instagram, and collects a baseline to compare against in a pilot. It closes the "problem not validated" gap in `docs/EVALUATION.md` §8.

**Do not** use or record data from the business that first described the problem; ask other sellers.

## Files

| File | Use |
|---|---|
| `survey.md` | A 12-question survey (5 minutes), to put into Google Forms or similar |
| `interview-guide.md` | A 15–20 minute semi-structured interview for 3–5 sellers who agree to talk |
| `responses-template.csv` | One row per survey response, matching the survey's question ids |
| `summarise.py` | Summarises the responses CSV into `findings.md` (counts, medians, answer shares) |

## Who to ask

Sellers who take orders or enquiries through Instagram DMs, any volume. Aim for 10–30 survey responses and 3–5 interviews. Record the recruitment channel (for example, a seller community group) because it biases who answers. Ask only about the business's process, never for customer messages or customer data.

## Consent and privacy

Start every survey and interview with the consent text in each file. Collect no names, handles or phone numbers in the responses file; use R1, R2, …. Store raw notes privately and delete them after the project.

## What would count as evidence

Decide before collecting, and report whichever way it goes:

- **The problem is common** if at least half of sellers handling 100+ DMs a day say they sometimes or often miss or forget replies (Q6), and they rate it 4 or 5 in importance (Q9).
- **Existing tools fall short** if most such sellers who use Meta Business Suite or another tool still report missed replies (Q5 × Q6).
- **The proposed features matter** by the ranking in Q10.

If the evidence goes against the project, report it: that is a valid finding and better than an untested claim.

## Running the summary

```bash
python docs/validation/summarise.py docs/validation/responses.csv
```

Writes `docs/validation/findings.md`.
