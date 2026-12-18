# fda-reporting-agent

A Claude Code project that drafts the SCAIL monthly status report from the
month's weekly and bi-weekly status reports. Design: *FDA monthly status
report agent — technical approach* (Dec 16, 2026).

**How it works end to end:** [docs/architecture.md](docs/architecture.md)
(a picture, a technical flowchart, and the plugin route).

![FDA reporting agent end to end](docs/architecture.svg)

## Setup

```bash
python3 -m venv .venv            # on Ubuntu without python3-venv:
                                 # python3 -m venv --without-pip --system-site-packages .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m pytest       # 80 tests, synthetic fixtures only
# without pip in the venv: python3 -m pip --python .venv/bin/python install -e ".[dev]"
```

Model access goes through Amazon Bedrock under the program's ATO. Endpoint
management installs a managed settings file (see
`docs/managed-settings.example.json`) that fixes the provider and model and
turns off telemetry; users cannot override it.

## First run: seed last month's baseline

The agent compares each month with the last published one. Before the first
run, a lead turns the last human-made monthly report into that baseline
(open risks, milestone dates, open incidents, the Change Request Log):

```bash
python -m fda_status seed 2026-10 --dry-run --from "<path>/FDA SCAIL - REI Monthly Status Report - November 10, 2026.docx"
python -m fda_status seed 2026-10 --from "<path>/FDA SCAIL - REI Monthly Status Report - November 10, 2026.docx"
```

This writes `history/2026-10/ledger.json`, which /publish otherwise writes.

## Monthly run

Optional: put the month's ServiceNow incident export and Jira export (CSV) in
`inbox/2026-11/_exports/` (column names in `config/exports.yaml`), so the
Program Update gets its Tier 3 count from ServiceNow.

```bash
# 1. Put the month's reports in inbox/2026-11/<team>/ (or point
#    config/sources.yaml at the OneDrive-synced SharePoint library).
source .venv/bin/activate
claude
> /monthly-report 2026-11        # coordinator: full run
> /team-section sirce 2026-11    # a lead: own chapter only
> /approve 2026-11 report        # lead only
> /publish 2026-11               # lead only: posts the report, saves the ledger
```

Headless, for a scheduled job (never approves or publishes):

```bash
scripts/headless-run.sh 2026-11   # writes out/2026-11/run.json
```

Evaluation gate, on a past month whose weekly reports and human-made monthly
report you both have (exit 1 below the threshold):

```bash
python -m fda_status evaluate 2026-10 --against "<October monthly>.docx" --threshold 0.9
```

## What is built

As of version 0.2.2, on https://github.com/dipam-reisys/fda-reporting-agent (`main`).

| Step | Skill | Script | Status |
| --- | --- | --- | --- |
| Ingest (DOCX and PPTX) | `/ingest` | `ingest` | Built; tested on the 6 sample reports and a synthetic deck |
| Extract | `extract-status` + `report-extractor` subagent | `validate` | Built; both in-month eNSpect samples extract and validate |
| Consolidate | `/consolidate` | `merge` | Built |
| Baseline | (lead, once) | `seed` | Built; October 2026 seeded |
| Verify | `/verify` | `checks --stage verify`, `override` | Built |
| Team section, draft | `/team-section`, `/draft` | `render` | Built; November 2026 drafted and rendered |
| Template | (once) | `make-template` | Built; `templates/monthly.docx` made from the October report |
| QA | `/qa` | `checks --stage qa` | Built |
| Evaluate | (CI gate) | `evaluate` | Built; needs a past month's weekly reports to run for real |
| Compare with a human-made report | (test) | `compare` | Built; run for real on November 2026 (see below) |
| Approve, publish | `/approve`, `/publish` | `approve`, `publish` | Built; publish also uploads through Graph when it is on |
| SharePoint through Graph | (scheduled run) | `sync` | Built, off until the app registration exists |
| Teams draft-ready notice | (scheduled run) | `notify` | Built, off until the webhook exists; Claude may not run it |
| Scheduled runs | — | `scripts/headless-run.sh`, `scripts/schedule/` | Built |
| ServiceNow and Jira exports | `/ingest` | `ingest`, `merge`, `checks` | Built: Tier 3 counts from ServiceNow, ticket cross-checks; needs real exports to confirm column names |
| PPTX briefing deck | `/monthly-report` | `deck` | Built; November 2026 deck made |
| Retention purge | — (lead or schedule) | `purge` | Built; a hook stops Claude from running it |
| Evaluation gate in CI | — | `.github/workflows/evaluate.yml` | Built; needs a self-hosted runner labelled `fda-boundary` and the `EVAL_*` repository variables |
| Picture-only slides read as images | `/ingest` | `ingest` | Built; needs LibreOffice and poppler on the runner |
| Plugin and marketplace | — | `scripts/build_plugin.py` | Built (`plugin/`, `.claude-plugin/marketplace.json`); format not yet tested with `/plugin install` |

A step that is not built exits with code 2 and the skill stops there.

## Results on the sample reports (November 2026)

`python -m fda_status ingest 2026-11` with the three eNSpect and three ALIS
samples:

- **Blocking:** the eNSpect "December 16" file has the same text as "December 2".
- **Filename date mismatch:** "December 16" (covers 11/18–12/1) and the ALIS
  `01052025` file (covers 12/22/25–01/05/26).
- **Outside the month:** all three ALIS reports; ALIS therefore has 0 of the 2
  reports its cadence expects.
- All 9 sections and 4 data tables found in every report, including the
  unstyled "DME Activities" heading and the Heading 1 body text.

November 2026, end to end: the lead excluded the duplicate "December 16"
file; the draft covers all 10 chapters (eNSpect from its reports, the 19
projects without a November report carrying their October open items); QA has
no blocking items and 13 acronyms for the style guide; render made
`out/2026-11/FDA_Monthly_Status_2026-11.docx` (22 tables) and a review copy
with 226 citation comments.

**Tested against the real November 2026 report** (submitted Dec 10), eNSpect
only, the one project with November input reports:
`python -m fda_status compare 2026-11 --against "<December 10 report>.docx"`.
Every item of the human report that is in the two input reports is in the
generated one: 27 ticket and release IDs, 18 lines, 3 milestones, 5 risks
(trigger dates match) and 21 incident and patching rows. Not in the inputs
(the human had another report and newer news): 2 tickets, 8 lines, 1
milestone, 2 milestone dates and 5 patching results; verify now asks the lead
for those dates and results. The test also found and fixed four gaps: rows
dated after the month were counted, carried rows were counted as the month's,
sprints and completed milestones were in the milestone table, and risks were
drafted without mitigation plans.

`merge 2026-11` on the two in-month eNSpect extracts: 14 incident tickets (12
resolved), 11 patching events (all lower environments), Risks #45–#49 open.

## Installing as a plugin

The repo is also an internal plugin marketplace (`fda-internal`) carrying the
skills and subagent as the `fda-status` plugin, for leads who want prompt
updates without a `git pull`. In Claude Code:

```
/plugin marketplace add https://github.com/dipam-reisys/fda-reporting-agent.git
/plugin install fda-status@fda-internal
```

A lead still works in a clone of this repo (the skills run `python -m
fda_status` and read `config/`). After editing a skill, run
`python scripts/build_plugin.py`; CI fails if `plugin/` is out of date. The
layout follows the standard plugin format but has not yet been tested with a
real `/plugin install`.

## Layout

```
CLAUDE.md                      project rules every skill follows
.claude/settings.json          permissions: no web tools, no reading inbox/, no writing history/ or publish/
.claude/agents/report-extractor.md
.claude/skills/<name>/SKILL.md monthly-report, ingest, extract-status, consolidate, verify,
                               team-section, draft (+ style-guide.md), qa, approve, publish
config/                        teams.yaml, section-map.yaml, sources.yaml
schema/status.schema.json      one extracted report
fda_status/                    deterministic scripts (python -m fda_status ...)
templates/                     official monthly Word template goes here (render uses a stand-in until then)
scripts/headless-run.sh        non-interactive /monthly-report run (sync, draft, notify)
scripts/schedule/              systemd timer and Windows Task Scheduler setup
scripts/build_plugin.py        packages .claude/ skills as plugin/ (fda-status) + .claude-plugin/marketplace.json
config/exports.yaml            ServiceNow / Jira export columns and mappings
.github/workflows/ci.yml       pytest and the plugin check on every pull request
.github/workflows/evaluate.yml Gate 2 evaluation on the in-boundary runner
.claude/hooks/                 blocks Claude from the lead-only commands
tests/                         pytest, synthetic DOCX fixtures built in conftest.py
inbox/ work/ out/ history/ publish/ audit.log    git-ignored: report content may hold CUI
```

Scripts live in one package rather than under each skill so they share the
parser and are tested together; each skill calls `python -m fda_status`.
