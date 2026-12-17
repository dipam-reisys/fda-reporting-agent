"""Graph sync, upload on publish and the Teams notice, against a fake HTTP layer."""

from __future__ import annotations

import json
import urllib.parse

import jwt
import pytest
import yaml
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

import fda_status.graph as graph
from fda_status.approval import Refused, approve, publish, report_path
from fda_status.config import load_config
from fda_status.graph import sync_inbox
from fda_status.notify import notify

ENV = {"FDA_GRAPH_CLIENT_SECRET": "s3cret", "FDA_TEAMS_WEBHOOK": "https://hooks.example/post"}


def _enable(repo, **extra):
    path = repo / "config" / "sources.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["graph"].update({"enabled": True, "tenant_id": "tid", "client_id": "cid"})
    for k in ("inbox", "publish", "history"):
        raw["graph"][k]["drive_id"] = f"drive-{k}"
    raw["teams"].update(extra)
    path.write_text(yaml.safe_dump(raw))
    return load_config(repo)


class FakeGraph:
    def __init__(self):
        self.calls = []
        self.uploads = {}
        self.throttle_once = False

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if url.endswith("/oauth2/v2.0/token"):
            return 200, {}, json.dumps({"access_token": "tok", "expires_in": 3600}).encode()
        if self.throttle_once:
            self.throttle_once = False
            return 429, {"Retry-After": "0"}, b""
        path = urllib.parse.unquote(url)
        if path.endswith("Weekly/2026-11:/children?$select=name,size,eTag,file,folder,@microsoft.graph.downloadUrl"):
            return 200, {}, json.dumps({"value": [{"name": "sirce", "folder": {}}, {"name": "notes.txt", "file": {}}]}).encode()
        if "Weekly/2026-11/sirce:/children" in path:
            return 200, {}, json.dumps({"value": [
                {"name": "eNSpect December 2.docx", "size": 4, "eTag": "e1", "file": {}, "@microsoft.graph.downloadUrl": "https://dl.example/1"},
                {"name": "~$lock.docx", "size": 1, "eTag": "x", "file": {}},
            ]}).encode()
        if url == "https://dl.example/1":
            assert "Authorization" not in headers  # pre-authenticated URL
            return 200, {}, b"DOCX"
        if method == "PUT" and url.endswith(":/content"):
            self.uploads[path] = body
            name = path.removesuffix(":/content").rsplit("/", 1)[-1]
            return 201, {}, json.dumps({"webUrl": "https://sp.example/" + name}).encode()
        if url.endswith(":/createUploadSession"):
            return 200, {}, json.dumps({"uploadUrl": "https://up.example/session"}).encode()
        if url == "https://up.example/session":
            rng = headers["Content-Range"]
            start, rest = rng.split(" ")[1].split("-")
            end, total = rest.split("/")
            self.uploads.setdefault("session", b"")
            self.uploads["session"] += body
            done = int(end) + 1 == int(total)
            return (201 if done else 202), {}, json.dumps({"webUrl": "https://sp.example/big"} if done else {}).encode()
        return 404, {}, b"not found"


def test_graph_is_off_by_default(repo):
    cfg = load_config(repo)
    with pytest.raises(Refused, match="Graph is off"):
        sync_inbox(cfg, "2026-11", FakeGraph(), ENV)


def test_sync_downloads_reports_and_skips_unchanged(repo):
    cfg = _enable(repo)
    fake = FakeGraph()
    fake.throttle_once = True  # a 429 is retried
    out = sync_inbox(cfg, "2026-11", fake, ENV)
    assert out["downloaded"] == ["sirce/eNSpect December 2.docx"]
    assert set(out["ignored"]) == {"notes.txt", "sirce/~$lock.docx"}
    assert (cfg.month_dir("inbox", "2026-11") / "sirce" / "eNSpect December 2.docx").read_bytes() == b"DOCX"
    token_call = next(c for c in fake.calls if c[1].endswith("/token"))
    assert token_call[1] == "https://login.microsoftonline.com/tid/oauth2/v2.0/token"
    assert b"client_secret=s3cret" in token_call[3] and b"scope=https%3A%2F%2Fgraph.microsoft.com%2F.default" in token_call[3]
    assert sync_inbox(cfg, "2026-11", FakeGraph(), ENV)["unchanged"] == ["sirce/eNSpect December 2.docx"]


def test_certificate_sign_in_sends_a_signed_assertion(repo, tmp_path):
    cfg = _enable(repo)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = tmp_path / "key.pem"
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    env = {"FDA_GRAPH_CERT_KEY": str(pem), "FDA_GRAPH_CERT_THUMBPRINT": "AB" * 20}
    fake = FakeGraph()
    sync_inbox(cfg, "2026-11", fake, env)
    form = urllib.parse.parse_qs(next(c for c in fake.calls if c[1].endswith("/token"))[3].decode())
    assert "client_secret" not in form
    assertion = form["client_assertion"][0]
    claims = jwt.decode(assertion, key.public_key(), algorithms=["RS256"], audience="https://login.microsoftonline.com/tid/oauth2/v2.0/token")
    assert claims["iss"] == claims["sub"] == "cid" and jwt.get_unverified_header(assertion)["x5t"]


def test_publish_uploads_report_and_ledger_when_graph_is_on(repo, monkeypatch):
    cfg = _enable(repo)
    fake = FakeGraph()
    real = graph.upload_published
    monkeypatch.setattr(graph, "upload_published", lambda *a, **k: real(*a, transport=fake, env=ENV))
    p = report_path(cfg, "2026-11")
    p.parent.mkdir(parents=True)
    p.write_bytes(b"report")
    approve(cfg, "2026-11", "report", by="Lead A")
    out = publish(cfg, "2026-11", by="Lead A")
    assert out["sharepoint"] == {"report_url": "https://sp.example/FDA_Monthly_Status_2026-11.docx", "ledger_url": "https://sp.example/ledger.json"}
    assert any(k.endswith("Monthly/2026-11/FDA_Monthly_Status_2026-11.docx:/content") for k in fake.uploads)
    assert any(k.endswith("Run History/2026-11/ledger.json:/content") for k in fake.uploads)


def test_large_files_upload_in_chunks(repo, tmp_path, monkeypatch):
    cfg = _enable(repo)
    monkeypatch.setattr(graph, "SIMPLE_UPLOAD_LIMIT", 10)
    monkeypatch.setattr(graph, "CHUNK", 8)
    big = tmp_path / "big.docx"
    big.write_bytes(b"0123456789abcdefghij")
    fake = FakeGraph()
    out = graph.Graph(graph.GraphSettings.load(cfg), fake, ENV).upload("publish", "2026-11", big)
    assert out["webUrl"] == "https://sp.example/big" and fake.uploads["session"] == big.read_bytes()


def test_publish_still_works_locally_when_the_upload_fails(repo, monkeypatch):
    cfg = _enable(repo)

    def boom(*a, **k):
        raise Refused("network down")

    monkeypatch.setattr(graph, "upload_published", boom)
    p = report_path(cfg, "2026-11")
    p.parent.mkdir(parents=True)
    p.write_bytes(b"report")
    approve(cfg, "2026-11", "report", by="Lead A")
    out = publish(cfg, "2026-11", by="Lead A")
    assert "network down" in out["sharepoint_error"] and (cfg.publish / "2026-11" / p.name).is_file()


def test_teams_notice_is_off_by_default_and_posts_a_card_when_on(repo):
    cfg = load_config(repo)
    with pytest.raises(Refused, match="Teams notice is off"):
        notify(cfg, "2026-11", FakeGraph(), ENV)
    cfg = _enable(repo, enabled=True, review_link="https://sp.example/Review/{month}")
    posted = []
    out = notify(cfg, "2026-11", lambda m, u, h, b: posted.append((u, json.loads(b))) or (200, {}, b"1"), ENV)
    assert out["posted"] and out["link"] == "https://sp.example/Review/2026-11"
    url, msg = posted[0]
    content = msg["attachments"][0]["content"]
    assert url == ENV["FDA_TEAMS_WEBHOOK"] and "2026-11" in content["body"][0]["text"]
    assert content["actions"][0]["url"] == "https://sp.example/Review/2026-11"
    with pytest.raises(Refused, match="FDA_TEAMS_WEBHOOK"):
        notify(cfg, "2026-11", FakeGraph(), {})
