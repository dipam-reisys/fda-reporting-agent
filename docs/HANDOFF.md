# Handoff: build status and work left

As of Dec 17, 2026 (end of day). Mirrors the "Build status and handoff" section of the
design doc (*FDA monthly status report agent — technical approach*), which
agents in this repo cannot open.

## Status

All three build phases and every feature in the design are coded (version
0.2.2), with 80 passing tests. The generated November 2026 report has been
compared with the real November report (eNSpect, the one project with input
reports): everything in both is found; see README "Results". November 2026 has
run end to end (draft and render). What is left is inputs from people and
switching on Graph and Teams once their registrations exist.

Code: folder `~/fda-reporting-agent` (renamed from `fda-status-agent` on Dec 18, 2026; the Python package and CLI stay `fda_status`), branch `build/phase-1`, latest build commit `36059d2` (version 0.2.2:
comparison with the human-made report and the fixes it found), on top of
`ec0a65a` (0.2.1), `2ea0d31` (0.2.0), `32a34c9` and `870ad74` (Phase 1).
Pushed on Dec 18, 2026 to https://github.com/dipam-reisys/fda-reporting-agent
(public; `main` and `build/phase-1` at `15e30aa`, `main` the default branch).

| Component | Status | Where |
| --- | --- | --- |
| Skills, subagent, settings | Done | `.claude/`, `CLAUDE.md` |
| Config: 20 projects, section map, paths, Graph and Teams blocks | Done; leads and most cadences TBD, paths local, Graph and Teams off | `config/` |
| Ingest, DOCX and PPTX | Done; PPTX keeps slide anchors, notes, charts, cell fills | `fda_status/ingest.py`, `docx_extract.py`, `pptx_extract.py` |
| Extraction schema, validator, subagent | Done; the two in-month eNSpect reports validate | `schema/`, `fda_status/validate.py`, `.claude/agents/report-extractor.md` |
| Consolidate | Done | `fda_status/merge.py`, `fda_status/tables.py` |
| Baseline | Done; October 2026 seeded | `fda_status/seed.py` |
| Verify and QA checks | Done | `fda_status/checks.py` |
| Template | Done; built from the October report | `fda_status/template.py`, `templates/monthly.docx` |
| Render | Done; November 2026 rendered | `fda_status/render.py` |
| Evaluation run | Done; not yet run on a real past month | `fda_status/evaluate.py` |
| Approve, publish, overrides, audit | Done | `fda_status/approval.py`, `fda_status/audit.py` |
| Graph sync and upload | Done, off | `fda_status/graph.py` |
| Teams draft-ready notice | Done, off; Claude is denied it | `fda_status/notify.py` |
| Headless runs, schedule, CI | Done | `scripts/`, `.github/workflows/ci.yml` |
| ServiceNow and Jira exports | Done; column names are the product defaults, to confirm against real exports | `fda_status/exports.py`, `config/exports.yaml` |
| PPTX briefing deck | Done; November 2026 deck made | `fda_status/deck.py` |
| Retention purge of `work/` | Done; Claude is denied it | `fda_status/purge.py` |
| Picture-only slides read as images | Done; needs LibreOffice and poppler on the runner | `fda_status/pptx_extract.py` |
| Plugin and marketplace | Done; format not yet tested with `/plugin install` | `scripts/build_plugin.py`, `plugin/`, `.claude-plugin/` |
| Hook blocking lead-only commands | Done | `.claude/hooks/block_lead_only.py`, `.claude/settings.json` |
| Evaluation gate in CI | Done; needs the in-boundary runner | `.github/workflows/evaluate.yml` |
| Comparison with a human-made report | Done; run on November 2026 | `fda_status/compare.py` |
| End-to-end diagrams (picture, flowchart, plugin route) | Done | `docs/architecture.md`, `docs/architecture.svg` |

## Inputs still needed, in order

1. **Lead review of November.** Read `out/2026-11/review_2026-11.md` and the review copy; record corrections with `override`; then `/approve 2026-11 report` and `/publish 2026-11`.
2. **Acronym definitions** for the 13 the November QA flagged (BIMO, CAC, ENS, FEI, FIPSS, FMS, GCS, NS, PCHF, PNSI, RTF, SCH, SYNACK): add them to `.claude/skills/draft/style-guide.md`.
3. **Leads and cadences** for every project in `config/teams.yaml` (only eNSpect and ALIS cadences are known).
4. **Synced SharePoint paths** in `config/sources.yaml` (inbox, history, publish), or the Graph settings below.
5. **October weekly reports for every project**, to run `evaluate 2026-10 --against <October monthly>` and agree the Gate 2 threshold.
6. **Template confirmation** from the program office (or their own template).
7. **Bedrock region and model** under the ATO, for `docs/managed-settings.example.json`.
8. **Graph app registration** (tenant ID, client ID, certificate, Sites.Selected grants, drive IDs), then `graph.enabled: true`.
9. **Teams webhook** and review-folder link, then `teams.enabled: true`.
10. ~~**A git remote**~~: done, https://github.com/dipam-reisys/fda-reporting-agent.
11. **A ServiceNow incident export and a Jira export** for one month, to confirm the column names in `config/exports.yaml` and the Tier 3 assignment groups.
12. **LibreOffice and poppler on the runner**, if any team sends decks with charts saved as pictures.
13. **A first `/plugin install fda-status@fda-internal`** from the pushed repo, to confirm the plugin format.
14. **A self-hosted runner inside the boundary** (label `fda-boundary`, Claude Code and managed settings installed) and the `EVAL_MONTH`, `EVAL_INBOX`, `EVAL_HUMAN_REPORT` repository variables, to switch on the evaluation gate.

## Rules for agents

1. Read `CLAUDE.md`, `README.md`, this file, then the docstring of the module you change.
2. Run `.venv/bin/python -m pytest` before and after every change. The venv was made with `--without-pip --system-site-packages` because WSL lacks `python3.14-venv`.
3. Logic goes in `fda_status/` as tested Python, never in skill prompts. The model only reads, judges sameness and writes.
4. Never commit real report content. Build fixtures with python-docx in `tests/conftest.py`; never copy report text into tests. Real samples are already in the git-ignored `inbox/2026-11/`.
5. CLI contract: one JSON object on stdout; exit 1 = refused or invalid, 2 = not built yet. Change JSON keys only together with the skills that read them.
6. Do not weaken `/approve` or `/publish`: keep `disable-model-invocation: true` and the publish hash check.
7. Work on a branch; commit or push only when the user asks.
8. Never write `history/` or `publish/`. Only `/publish`, or `seed` run when the user says so, writes there.
