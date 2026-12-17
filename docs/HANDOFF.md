# Handoff: build status and work left

As of Dec 17, 2026. Mirrors the "Build status and handoff" section of the
design doc (*FDA monthly status report agent — technical approach*), which
agents in this repo cannot open.

## Status

Phase 1 is built: every step from ingest to publish runs, with 43 passing
tests. What is left needs inputs from people (below), not more code.

| Component | Status | Where |
| --- | --- | --- |
| Layout, `CLAUDE.md`, `.claude/settings.json`, 10 skills, `report-extractor` subagent | Done | `.claude/`, `CLAUDE.md` |
| Config: 20 projects in chapter order, section map, source paths | Done; leads and most cadences TBD, paths point at local folders | `config/` |
| Ingest | Done; tested on the 6 sample reports | `fda_status/ingest.py`, `fda_status/docx_extract.py` |
| Extraction schema, validator, subagent | Done; both in-month eNSpect reports extract and validate | `schema/`, `fda_status/validate.py`, `.claude/agents/report-extractor.md` |
| Consolidate | Done: risks by number or recorded judgement, rows by ticket, due history, carry-forward, counts, field overrides | `fda_status/merge.py`, `fda_status/tables.py` |
| Baseline from the last monthly report | Done; parses all 20 projects and 26 change requests of the October report | `fda_status/seed.py` |
| Verify checks | Done | `fda_status/checks.py` |
| QA checks | Done | `fda_status/checks.py`, `.claude/skills/qa/` |
| Render | Done with a stand-in template; clean copy + review copy with citation comments | `fda_status/render.py`, `templates/README.md` |
| Evaluation run | Done; not yet run on a real past month | `fda_status/evaluate.py` |
| Approve, publish, overrides, audit log | Done | `fda_status/approval.py`, `fda_status/audit.py` |
| Headless run, CI | Done | `scripts/headless-run.sh`, `.github/workflows/ci.yml` |
| PPTX input, Microsoft Graph, Teams review link | Phase 3; not started (python-pptx is not installed) | none yet |

## Work left, in order

Each task ends with `.venv/bin/python -m pytest` passing and the status table
in `README.md` (and here) updated.

- [x] **Seed the October baseline** (done Dec 17, 2026, with the user's go-ahead; agents may not write `history/` otherwise):
  `python -m fda_status seed 2026-10 --from "<FDA SCAIL - REI Monthly Status Report - November 10, 2026.docx>"`.
- [ ] **Settle the November blocking issue**: the December 16 eNSpect file duplicates December 2 (`/verify 2026-11`), then `/draft` and `/qa` November.
- [ ] **Official template**: prepare `templates/monthly.docx` as `templates/README.md` says; check the render against the October report's look.
- [ ] **Evaluation on a real month**: once every project's October weekly reports arrive, run the month through and `evaluate 2026-10 --against <October monthly>`; agree the threshold for Gate 2.
- [ ] **Fill in config**: leads and cadences in `teams.yaml`, synced SharePoint paths in `sources.yaml`.
- [ ] **Commit** this work on its branch once the user asks (check `git status` lists nothing under `inbox/`, `work/`, `out/`, `history/` or `publish/`).
- [ ] **Phase 3**: PPTX ingest (add python-pptx, a `pptx_extract.py` with `[S<n>]` anchors and fixtures), Microsoft Graph in place of the synced folders, scheduled headless runs on a runner inside the boundary.

## Rules for agents

1. Read `CLAUDE.md`, `README.md`, this file, then the docstring of the module you change.
2. Run `.venv/bin/python -m pytest` before and after every change. The venv was made with `--without-pip --system-site-packages` because WSL lacks `python3.14-venv`.
3. Logic goes in `fda_status/` as tested Python, never in skill prompts. The model only reads, judges sameness and writes.
4. Never commit real report content. Build fixtures with python-docx in `tests/conftest.py`; never copy report text into tests. Real samples are already in the git-ignored `inbox/2026-11/`.
5. CLI contract: one JSON object on stdout; exit 1 = refused or invalid, 2 = not built yet. Change JSON keys only together with the skills that read them.
6. Do not weaken `/approve` or `/publish`: keep `disable-model-invocation: true` and the publish hash check.
7. Work on a branch; commit or push only when the user asks.
