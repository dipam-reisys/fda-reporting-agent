"""notify: tell the coordinator's Teams channel that a draft is ready (Phase 3). Off by default.

Run by scripts/headless-run.sh after an unattended /monthly-report, never by
the model (the project settings deny it to Claude). It posts a short notice,
not report content: the month, whether QA has blocking items, and a link to
the review checklist and draft in the SharePoint review folder.

Switched on by `teams.enabled: true` in config/sources.yaml. The webhook URL
(a Teams Workflows "post to a channel when a webhook request is received"
URL, or an incoming webhook) comes from the environment variable named by
teams.webhook_env (default FDA_TEAMS_WEBHOOK), never from the repo.
teams.review_link is the folder where reviewers open the draft, with {month}
filled in.
"""

from __future__ import annotations

import json
import os

import yaml

from .approval import Refused
from .checks import run_checks
from .config import Config, check_month
from .graph import Transport, urllib_transport


def _settings(cfg: Config) -> dict:
    raw = yaml.safe_load((cfg.root / "config" / "sources.yaml").read_text(encoding="utf-8")) or {}
    return raw.get("teams") or {}


def card(month: str, qa: dict, link: str) -> dict:
    blocking = qa.get("blocking_open", 0)
    status = f"{blocking} blocking item(s) need a lead in /verify or /qa" if blocking else "no blocking items; ready for lead review"
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [
                        {"type": "TextBlock", "weight": "Bolder", "size": "Medium", "text": f"SCAIL monthly status report draft: {month}"},
                        {"type": "TextBlock", "wrap": True, "text": f"QA: {status}. Warnings: {len(qa.get('open', [])) - blocking}."},
                        {"type": "TextBlock", "wrap": True, "text": "Nothing is approved or published until a lead runs /approve and /publish."},
                    ],
                    "actions": [{"type": "Action.OpenUrl", "title": "Open the review folder", "url": link}] if link else [],
                },
            }
        ],
    }


def notify(cfg: Config, month: str, transport: Transport = urllib_transport, env: dict | None = None) -> dict:
    check_month(month)
    s = _settings(cfg)
    if not s.get("enabled"):
        raise Refused("the Teams notice is off: set teams.enabled in config/sources.yaml once the webhook exists")
    env = os.environ if env is None else env
    var = s.get("webhook_env") or "FDA_TEAMS_WEBHOOK"
    url = env.get(var)
    if not url:
        raise Refused(f"no webhook URL: set the {var} environment variable")
    qa = run_checks(cfg, month, "qa")
    link = (s.get("review_link") or "").format(month=month)
    status, _h, body = transport("POST", url, {"Content-Type": "application/json"}, json.dumps(card(month, qa, link)).encode())
    if status >= 300:
        raise Refused(f"Teams webhook failed ({status}): {body[:200].decode(errors='replace')}")
    return {"month": month, "posted": True, "blocking_open": qa.get("blocking_open", 0), "link": link}
