# Changelog

The `fda-status` plugin and the `fda_status` package share one version
(`pyproject.toml`). Rebuild the plugin after any skill change:
`python scripts/build_plugin.py`.

## 0.2.1 (Dec 17, 2026)

- A PreToolUse hook (`.claude/hooks/block_lead_only.py`) blocks Claude from
  running the purge and Teams-notice commands anywhere in a Bash call; the
  deny rules alone matched only commands that start with them.
- `evaluate` reports RAG accuracy (not applicable while reports carry no RAG
  status) and has `--summary` for CI logs.
- Evaluation gate workflow (`.github/workflows/evaluate.yml`) for a
  self-hosted runner inside the boundary; skipped until `EVAL_MONTH` is set.
- The consolidate and draft skills no longer describe merge and render as
  unbuilt.

## 0.2.0 (Dec 17, 2026)

- ServiceNow and Jira CSV exports (`inbox/<month>/_exports/`): Tier 3 counts
  from ServiceNow; verify cross-checks report tickets and DME IDs.
- PPTX briefing deck from the draft (`python -m fda_status deck`).
- Retention purge of `work/<month>/` after publication (`purge`).
- Picture-only slides rendered to images with LibreOffice when installed.
- PPTX report ingest, Word template from a human-made monthly report,
  Microsoft Graph sync and upload, Teams draft-ready notice (both off by
  default), scheduled runs.
- Packaged as the `fda-status` plugin in the `fda-internal` marketplace.

## 0.1.0 (Dec 17, 2026)

- Phase 1: ingest, extract, consolidate, seed, verify, draft, render, QA,
  evaluate, approve and publish.
