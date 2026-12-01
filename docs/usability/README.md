# Usability study kit

A small, timed usability test of the DM Manager dashboard with the System Usability Scale (SUS) questionnaire (Brooke, 1996). It closes the "usability study" gap listed in `docs/EVALUATION.md` §8 and the report's Section 8.2.4.

**What it can show:** where people get stuck, how long the core tasks take, and a SUS score. **What it cannot show:** with 3–5 participants, results find usability problems; they are not statistically general. Participants are not real shop agents unless you recruit some; say so when reporting.

## Files

| File | Use |
|---|---|
| `tasks.md` | The script the facilitator reads, the task cards and the success criteria |
| `sus.md` | The 10-item SUS questionnaire to give each participant after the tasks |
| `results-template.csv` | One row per participant: task outcomes, times and SUS answers |
| `score.py` | Computes SUS scores, task success rates and times, and writes `summary.md` |

## Procedure (about 20 minutes per participant)

1. **Prepare.** Use the live demo (`https://dm-manager-pfwi.onrender.com/app`, opened a few minutes early so it is awake) or a local copy with fresh demo data (`npm run demo:reset`, then start the server). Reset the demo between participants if a previous session changed what the tasks rely on.
2. **Consent.** Read the consent paragraph in `tasks.md`. Record no names: use P1, P2, …. No screen recording unless the participant agrees.
3. **Tasks.** Read each task aloud and hand over its card. Start the timer when they start, stop it when they say "done" or after the time limit. Do not help; if they ask, say "do what you would normally do". Note where they hesitate.
4. **SUS.** Immediately after the tasks, the participant fills in `sus.md` (1–5 per item) without discussion.
5. **Debrief.** Ask the two open questions at the end of `tasks.md` and write down the answers verbatim.
6. **Record.** Copy `results-template.csv` to `results.csv` and fill one row per participant.
7. **Score.** `python docs/usability/score.py docs/usability/results.csv` writes `docs/usability/summary.md`.

## Reporting

Report participant count and background, each task's success rate and median time, the mean SUS score with its range, and the main problems observed. A commonly cited reference point is an average SUS around 68 across many studies (Sauro, 2011); treat it as context, not a pass mark. Do not change the data after scoring, and report failures as they happened.
