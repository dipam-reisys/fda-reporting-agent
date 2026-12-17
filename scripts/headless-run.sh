#!/usr/bin/env bash
# Non-interactive monthly run, for the coordinator or a scheduled job (Phase 3).
#
#   scripts/headless-run.sh 2026-11
#   scripts/headless-run.sh previous     # the month that just ended (for a schedule)
#
# With graph.enabled in config/sources.yaml, the month's reports are first
# downloaded from SharePoint (python -m fda_status sync).
#
# Runs /monthly-report without a person at the terminal and writes Claude's
# JSON result to out/<month>/run.json. It never approves or publishes: those
# skills set disable-model-invocation, so only a lead typing /approve and
# /publish can run them. A run that hits a blocking issue (a duplicate file, a
# vanished risk) stops there and says so in run.json; the lead settles it in an
# interactive session with /verify.
set -euo pipefail

month="${1:?usage: scripts/headless-run.sh YYYY-MM | previous}"
if [[ "$month" == previous ]]; then
  month="$(date -d "$(date +%Y-%m-01) -1 day" +%Y-%m)"   # the month that just ended
fi
[[ "$month" =~ ^[0-9]{4}-(0[1-9]|1[0-2])$ ]] || { echo "month must look like 2026-11" >&2; exit 1; }

cd "$(dirname "$0")/.."
mkdir -p "out/$month"
python="${PYTHON:-.venv/bin/python}"
"$python" -m fda_status sync "$month" > "out/$month/sync.json" 2>&1 || true   # off unless graph.enabled
claude -p "/monthly-report $month" --output-format json > "out/$month/run.json"
echo "wrote out/$month/run.json"

# Draft-ready notice to the coordinator's Teams channel, when switched on in
# config/sources.yaml (teams.enabled). Exit 1 = off or not configured: skip quietly.
# Delete working files of months published longer ago than retention.work_days.
"$python" -m fda_status purge > "out/$month/purge.json" 2>&1 || true

if "$python" -m fda_status notify "$month" > "out/$month/notify.json" 2>&1; then
  echo "posted the draft-ready notice to Teams"
fi
