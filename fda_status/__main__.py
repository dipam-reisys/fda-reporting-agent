"""Command line for the skills: python -m fda_status <command> ...

Every command prints one JSON object on stdout for the skill to read.
Exit codes: 0 ok, 1 refused or invalid, 2 not built yet.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import audit
from .approval import Refused, approve, override, publish
from .checks import run_checks
from .config import check_month, load_config
from .compare import compare
from .deck import build_deck
from .evaluate import evaluate
from .graph import sync_inbox
from .notify import notify
from .purge import purge
from .ingest import ingest, summary
from .merge import consolidate
from .render import render
from .seed import seed_ledger
from .template import make_template
from .validate import validate_file


def _month(value: str) -> str:
    try:
        return check_month(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fda_status")
    ap.add_argument("--root", help="repo root (default: this checkout)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ingest", help="find, convert and hash the month's reports")
    p.add_argument("month", type=_month)

    p = sub.add_parser("sync", help="download the month's reports from SharePoint through Graph (when switched on)")
    p.add_argument("month", type=_month)

    p = sub.add_parser("notify", help="post a draft-ready notice to Teams (scheduled runs only; when switched on)")
    p.add_argument("month", type=_month)

    p = sub.add_parser("purge", help="delete work/<month> for published months past the retention period (not for Claude)")
    p.add_argument("--days", type=int, help="override retention.work_days in config/sources.yaml")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("validate", help="check one extract against the schema and its citations")
    p.add_argument("month", type=_month)
    p.add_argument("extract")

    p = sub.add_parser("merge", help="consolidate extracts per project")
    p.add_argument("month", type=_month)

    p = sub.add_parser("seed", help="turn the last human-made monthly report into the run-history baseline")
    p.add_argument("month", type=_month, help="the month that report covers, e.g. 2026-10")
    p.add_argument("--from", dest="source", required=True, help="path to the monthly report .docx")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="parse and summarize; write nothing")

    p = sub.add_parser("checks", help="list open issues for /verify or /qa")
    p.add_argument("month", type=_month)
    p.add_argument("--stage", choices=["verify", "qa"], default="verify")

    p = sub.add_parser("override", help="record a lead's correction")
    p.add_argument("month", type=_month)
    p.add_argument("--item", required=True, help="issue id from checks, or a field path")
    p.add_argument("--value", required=True)
    p.add_argument("--note", default="")
    p.add_argument("--by", required=True)

    p = sub.add_parser("compare", help="item-by-item comparison with the human-made monthly report")
    p.add_argument("month", type=_month)
    p.add_argument("--against", required=True)
    p.add_argument("--summary", action="store_true", help="scores and counts only (for CI logs)")

    p = sub.add_parser("deck", help="build the PPTX briefing from the month's draft")
    p.add_argument("month", type=_month)

    p = sub.add_parser("make-template", help="build templates/monthly.docx from a human-made monthly report")
    p.add_argument("--from", dest="source", required=True)
    p.add_argument("--replace", action="store_true")

    p = sub.add_parser("render", help="fill the Word template from the drafted sections")
    p.add_argument("month", type=_month)

    p = sub.add_parser("evaluate", help="score the agent's month against the human-made monthly report")
    p.add_argument("month", type=_month)
    p.add_argument("--against", required=True, help="the human-made monthly report .docx for the same month")
    p.add_argument("--threshold", type=float, default=0.9)
    p.add_argument("--summary", action="store_true", help="print scores only, no missed items (for CI logs)")

    p = sub.add_parser("approve", help="lock a team section or the report")
    p.add_argument("month", type=_month)
    p.add_argument("target", help="'report' or a team slug from teams.yaml")
    p.add_argument("--by", required=True)

    p = sub.add_parser("publish", help="post the approved report and save the ledger")
    p.add_argument("month", type=_month)
    p.add_argument("--by", required=True)
    p.add_argument("--replace", action="store_true", help="publish a corrected version over an earlier one")

    args = ap.parse_args(argv)
    cfg = load_config(args.root)

    try:
        if args.cmd == "ingest":
            result = summary(ingest(cfg, args.month))
        elif args.cmd == "sync":
            result = sync_inbox(cfg, args.month)
        elif args.cmd == "notify":
            result = notify(cfg, args.month)
        elif args.cmd == "purge":
            result = purge(cfg, args.days, args.dry_run)
            audit.record(cfg.root, "purge", None, **result)
            print(json.dumps(result, indent=2))
            return 0
        elif args.cmd == "validate":
            errors = validate_file(args.extract, cfg.month_dir("work", args.month))
            result = {"extract": args.extract, "valid": not errors, "errors": errors}
            print(json.dumps(result, indent=2))
            return 0 if not errors else 1
        elif args.cmd == "merge":
            result = consolidate(cfg, args.month)
        elif args.cmd == "seed":
            result = seed_ledger(cfg, args.month, args.source, args.replace, args.dry_run)
        elif args.cmd == "checks":
            result = run_checks(cfg, args.month, args.stage)
        elif args.cmd == "override":
            result = override(cfg, args.month, args.item, args.value, args.note, args.by)
        elif args.cmd == "compare":
            result = compare(cfg, args.month, args.against)
            if args.summary:
                result = {k: result[k] for k in ("month", "projects_compared", "scores", "counts")}
        elif args.cmd == "deck":
            result = build_deck(cfg, args.month)
        elif args.cmd == "make-template":
            result = make_template(cfg, args.source, args.replace)
        elif args.cmd == "render":
            result = render(cfg, args.month)
        elif args.cmd == "evaluate":
            result = evaluate(cfg, args.month, args.against, args.threshold)
            audit.record(cfg.root, "evaluate", args.month, passed=result["passed"], scores=result["scores"])
            if args.summary:  # report content (missed items) stays in out/<month>/evaluation_<month>.json
                result = {k: result[k] for k in ("month", "threshold", "scores", "below_threshold", "passed", "rag_note")} | {"projects_scored": len(result["projects_scored"])}
            print(json.dumps(result, indent=2))
            return 0 if result["passed"] else 1
        elif args.cmd == "approve":
            result = approve(cfg, args.month, args.target, args.by)
        elif args.cmd == "publish":
            result = publish(cfg, args.month, args.by, args.replace)
        else:  # pragma: no cover
            ap.error(args.cmd)
    except Refused as e:
        print(json.dumps({"refused": str(e)}))
        audit.record(cfg.root, args.cmd, getattr(args, "month", None), refused=str(e))
        return 1
    except NotImplementedError as e:
        print(json.dumps({"not_built_yet": str(e)}))
        return 2

    if args.cmd in ("approve", "publish", "override"):
        audit.record(cfg.root, args.cmd, args.month, **result)  # who, what, hashes
    else:
        audit.record(cfg.root, args.cmd, getattr(args, "month", None), result_keys=sorted(result))
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
