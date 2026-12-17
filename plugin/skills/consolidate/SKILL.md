---
name: consolidate
description: Merge each project's extracts for the month into one record - risks by number, tables by ticket, latest milestone dates, rolled-up accomplishments - with last month's ledger as the baseline. Use after extract-status.
argument-hint: YYYY-MM
---

1. Run `python -m fda_status merge $ARGUMENTS`.
   If it refuses (exit code 1, for example no ingest yet), say why and stop.
2. If the output lists `needs_judgement` (risks or issues without a number),
   decide for each pair whether they are the same item, from `a_text` and
   `b_text`. Write every decision, with a one-line reason, to
   `work/$ARGUMENTS/risk_matches.json`, copying `project`, `a` and `b` exactly:
   `[{"project": "eNSpect", "a": "...", "b": "...", "same": true, "reason": "..."}]`.
   Run merge again. The lead sees the reasons in /verify.
3. Summarize per project: risks opened or closed, milestones that moved,
   counts the script computed. Never compute counts yourself.
