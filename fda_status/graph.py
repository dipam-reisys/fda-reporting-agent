"""Microsoft Graph in place of the OneDrive-synced folders (Phase 3). Off by default.

Switched on by `graph.enabled: true` in config/sources.yaml, once the program
has an Azure app registration with the Sites.Selected application permission,
granted read on the weekly-reports library and write on the monthly and
run-history libraries. Nothing here runs while it is off.

- sync <month>: download inbox/<month>/<team>/*.docx|*.pptx from the weekly
  library folder <inbox.folder>/<month>/<team>/. Files already downloaded with
  the same size and eTag are skipped; nothing in the library is changed.
- publish (lead only, via /publish): after the local copy, upload the report to
  <publish.folder>/<month>/ and the ledger to <history.folder>/<month>/.

Sign-in is app-only (client credentials):
- a certificate (preferred): FDA_GRAPH_CERT_KEY (PEM private key path) and
  FDA_GRAPH_CERT_THUMBPRINT (SHA-1 hex); needs the cryptography and PyJWT
  packages (pip install -e ".[graph]")
- or a client secret: FDA_GRAPH_CLIENT_SECRET
Secrets come from the environment, never from the repo.

Hosts default to the commercial cloud. For GCC High set
authority_host: login.microsoftonline.us and graph_host: graph.microsoft.us.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .approval import Refused
from .config import Config, check_month

SUFFIXES = (".docx", ".pptx")
SIMPLE_UPLOAD_LIMIT = 4 * 1024 * 1024
CHUNK = 5 * 320 * 1024  # upload sessions take multiples of 320 KiB

# transport(method, url, headers, body) -> (status, headers, body); swapped out in tests
Transport = Callable[[str, str, dict, bytes | None], tuple[int, dict, bytes]]


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


@dataclass
class GraphSettings:
    enabled: bool = False
    tenant_id: str = ""
    client_id: str = ""
    authority_host: str = "login.microsoftonline.com"
    graph_host: str = "graph.microsoft.com"
    locations: dict = field(default_factory=dict)  # inbox / publish / history -> {drive_id, folder}

    @classmethod
    def load(cls, cfg: Config) -> "GraphSettings":
        import yaml

        raw = (yaml.safe_load((cfg.root / "config" / "sources.yaml").read_text(encoding="utf-8")) or {}).get("graph") or {}
        return cls(
            enabled=bool(raw.get("enabled")),
            tenant_id=str(raw.get("tenant_id") or ""),
            client_id=str(raw.get("client_id") or ""),
            authority_host=raw.get("authority_host") or cls.authority_host,
            graph_host=raw.get("graph_host") or cls.graph_host,
            locations={k: raw[k] for k in ("inbox", "publish", "history") if isinstance(raw.get(k), dict)},
        )


class Graph:
    def __init__(self, settings: GraphSettings, transport: Transport = urllib_transport, env: dict | None = None):
        if not settings.enabled:
            raise Refused("Microsoft Graph is off: set graph.enabled in config/sources.yaml once the app registration exists")
        missing = [k for k in ("tenant_id", "client_id") if not getattr(settings, k)]
        if missing:
            raise Refused(f"graph settings missing in config/sources.yaml: {', '.join(missing)}")
        self.s = settings
        self.transport = transport
        self.env = os.environ if env is None else env
        self._token: tuple[str, float] | None = None

    # ------------------------------------------------------------ auth

    def _assertion(self, token_url: str) -> str:
        import jwt  # PyJWT, with cryptography for RS256

        key = Path(self.env["FDA_GRAPH_CERT_KEY"]).read_text(encoding="utf-8")
        thumb = bytes.fromhex(self.env["FDA_GRAPH_CERT_THUMBPRINT"].replace(":", ""))
        import base64

        now = int(time.time())
        claims = {"aud": token_url, "iss": self.s.client_id, "sub": self.s.client_id, "jti": str(uuid.uuid4()), "nbf": now, "exp": now + 600}
        return jwt.encode(claims, key, algorithm="RS256", headers={"x5t": base64.urlsafe_b64encode(thumb).decode().rstrip("=")})

    def token(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        url = f"https://{self.s.authority_host}/{self.s.tenant_id}/oauth2/v2.0/token"
        form = {"client_id": self.s.client_id, "scope": f"https://{self.s.graph_host}/.default", "grant_type": "client_credentials"}
        if self.env.get("FDA_GRAPH_CERT_KEY") and self.env.get("FDA_GRAPH_CERT_THUMBPRINT"):
            form["client_assertion_type"] = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
            form["client_assertion"] = self._assertion(url)
        elif self.env.get("FDA_GRAPH_CLIENT_SECRET"):
            form["client_secret"] = self.env["FDA_GRAPH_CLIENT_SECRET"]
        else:
            raise Refused("no Graph credential: set FDA_GRAPH_CERT_KEY + FDA_GRAPH_CERT_THUMBPRINT, or FDA_GRAPH_CLIENT_SECRET")
        status, _h, body = self.transport("POST", url, {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(form).encode())
        if status != 200:
            raise Refused(f"Graph sign-in failed ({status}): {body[:300].decode(errors='replace')}")
        data = json.loads(body)
        self._token = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
        return self._token[0]

    # ------------------------------------------------------------ calls

    def _call(self, method: str, url: str, body: bytes | None = None, headers: dict | None = None, auth: bool = True) -> tuple[int, dict, bytes]:
        h = dict(headers or {})
        if auth:
            h["Authorization"] = f"Bearer {self.token()}"
        for attempt in range(4):
            status, rh, data = self.transport(method, url, h, body)
            if status in (429, 503) and attempt < 3:
                time.sleep(min(int(rh.get("Retry-After", 2 ** attempt)), 30))
                continue
            return status, rh, data
        return status, rh, data  # pragma: no cover

    def _json(self, method: str, url: str, payload: dict | None = None) -> dict:
        body = json.dumps(payload).encode() if payload is not None else None
        status, _h, data = self._call(method, url, body, {"Content-Type": "application/json"} if body else None)
        if status >= 300:
            raise Refused(f"Graph {method} {url} failed ({status}): {data[:300].decode(errors='replace')}")
        return json.loads(data) if data else {}

    def _loc(self, kind: str) -> tuple[str, str]:
        loc = self.s.locations.get(kind) or {}
        if not loc.get("drive_id"):
            raise Refused(f"graph.{kind}.drive_id is not set in config/sources.yaml")
        return loc["drive_id"], str(loc.get("folder", "")).strip("/")

    def _item_url(self, drive: str, path: str) -> str:
        quoted = urllib.parse.quote(path.strip("/"))
        return f"https://{self.s.graph_host}/v1.0/drives/{drive}/root:/{quoted}"

    def children(self, drive: str, path: str) -> list[dict]:
        url = self._item_url(drive, path) + ":/children?$select=name,size,eTag,file,folder,@microsoft.graph.downloadUrl"
        items: list[dict] = []
        while url:
            page = self._json("GET", url)
            items += page.get("value", [])
            url = page.get("@odata.nextLink")
        return items

    def download(self, item: dict, dest: Path) -> None:
        url = item.get("@microsoft.graph.downloadUrl")
        if not url:
            raise Refused(f"no download URL for {item.get('name')}")
        status, _h, data = self._call("GET", url, auth=False)  # pre-authenticated, short-lived
        if status != 200:
            raise Refused(f"download of {item.get('name')} failed ({status})")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(dest)

    def upload(self, kind: str, month: str, local: Path) -> dict:
        drive, folder = self._loc(kind)
        remote = f"{folder}/{month}/{local.name}".strip("/")
        data = local.read_bytes()
        if len(data) <= SIMPLE_UPLOAD_LIMIT:
            status, _h, body = self._call("PUT", self._item_url(drive, remote) + ":/content", data, {"Content-Type": "application/octet-stream"})
            if status >= 300:
                raise Refused(f"upload of {local.name} failed ({status}): {body[:300].decode(errors='replace')}")
            return json.loads(body)
        session = self._json("POST", self._item_url(drive, remote) + ":/createUploadSession", {"item": {"@microsoft.graph.conflictBehavior": "replace"}})
        url, total, result = session["uploadUrl"], len(data), {}
        for start in range(0, total, CHUNK):
            chunk = data[start : start + CHUNK]
            end = start + len(chunk) - 1
            status, _h, body = self._call("PUT", url, chunk, {"Content-Range": f"bytes {start}-{end}/{total}", "Content-Length": str(len(chunk))}, auth=False)
            if status >= 300:
                raise Refused(f"upload of {local.name} failed at byte {start} ({status})")
            if status in (200, 201):
                result = json.loads(body)
        return result


# ---------------------------------------------------------------- commands


def sync_inbox(cfg: Config, month: str, transport: Transport = urllib_transport, env: dict | None = None) -> dict:
    """Download the month's weekly reports from SharePoint into inbox/<month>/<team>/."""
    check_month(month)
    g = Graph(GraphSettings.load(cfg), transport, env)
    drive, folder = g._loc("inbox")
    inbox = cfg.month_dir("inbox", month)
    state_path = cfg.month_dir("work", month) / "graph_sync.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    got, skipped, ignored = [], [], []
    for team in g.children(drive, f"{folder}/{month}"):
        if "folder" not in team:
            ignored.append(team["name"])
            continue
        for item in g.children(drive, f"{folder}/{month}/{team['name']}"):
            name = item["name"]
            rel = f"{team['name']}/{name}"
            if "file" not in item or not name.lower().endswith(SUFFIXES) or name.startswith("~$"):
                ignored.append(rel)
                continue
            dest = inbox / team["name"] / name
            if dest.is_file() and state.get(rel) == item.get("eTag") and dest.stat().st_size == item.get("size"):
                skipped.append(rel)
                continue
            g.download(item, dest)
            state[rel] = item.get("eTag")
            got.append(rel)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return {"month": month, "downloaded": got, "unchanged": skipped, "ignored": ignored}


def upload_published(cfg: Config, month: str, report: Path, ledger: Path, transport: Transport = urllib_transport, env: dict | None = None) -> dict | None:
    """Called by publish: upload the report and ledger when Graph is on; None when it is off."""
    settings = GraphSettings.load(cfg)
    if not settings.enabled:
        return None
    g = Graph(settings, transport, env)
    rep = g.upload("publish", month, report)
    led = g.upload("history", month, ledger)
    return {"report_url": rep.get("webUrl"), "ledger_url": led.get("webUrl")}
