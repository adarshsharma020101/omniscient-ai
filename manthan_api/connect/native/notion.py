"""Notion: policy pages -> world_policy (tier 1) with version hashes; manifest-declared case-note write (C2)."""
from __future__ import annotations

import os

import httpx

from ...db.core import Database
from ...util import sha256_hex, utcnow
from .. import manifest as mf
from ..ingest import ingest_record

FIXTURE_PAGES = [{"id": "page_refund_policy", "title": "Refund policy",
                  "body": "Refund policy (Notion): pro-rata credit for undelivered items; credits up to $1,000 may be auto-approved.",
                  "auto_approve_cap_minor": 100000, "last_edited_time": "2026-11-13T00:00:00.000000Z"}]


def _text(props: dict, key: str) -> str:
    prop = props.get(key, {})
    return "".join(t["plain_text"] for t in prop.get("rich_text", prop.get("title", [])))


def _page(p: dict, props: dict) -> dict:
    t = p["last_edited_time"]
    return {"id": p["id"], "title": _text(props, "Name") or _text(props, "Title"), "body": _text(props, "Body"),
            "auto_approve_cap_minor": int((props.get("AutoApproveCapMinor") or {}).get("number") or 0),
            "last_edited_time": t.replace("Z", ".000000Z") if "." not in t else t}


class NotionClient:
    def __init__(self, api_key: str | None = None, database_id: str | None = None, transport: httpx.BaseTransport | None = None):
        self.key = api_key if api_key is not None else os.environ.get("NOTION_API_KEY", "")
        self.database_id = database_id or os.environ.get("NOTION_POLICY_DB", "")
        self.http = httpx.Client(transport=transport, timeout=20.0)

    @property
    def mode(self) -> str:
        return "live" if self.key and self.database_id else "fixture"

    def _h(self) -> dict:
        return {"Authorization": f"Bearer {self.key}", "Notion-Version": "2022-06-28"}

    def fetch_policy_pages(self) -> list[dict]:
        if self.mode == "fixture":
            return FIXTURE_PAGES
        r = self.http.post(f"https://api.notion.com/v1/databases/{self.database_id}/query", headers=self._h(), json={})
        r.raise_for_status()
        pages = []
        for p in r.json()["results"]:
            props = p["properties"]
            pages.append(_page(p, props))
        return pages

    def append_block(self, page_id: str, text: str) -> dict:
        if self.mode == "fixture":
            return {"fixture": True, "page": page_id, "text": text}
        r = self.http.patch(f"https://api.notion.com/v1/blocks/{page_id}/children", headers=self._h(), json={"children": [
            {"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": text[:1900]}}]}}]})
        r.raise_for_status()
        return r.json()


def sync_policies(db: Database, org_id: str, client: NotionClient, connection_id: str = "conn_notion") -> dict:
    """A changed page body produces a new version hash -> a new bitemporal row -> dependent tools go stale."""
    changed = 0
    for p in client.fetch_policy_pages():
        vh = sha256_hex(p["body"])[:12]

        def _do(c, p=p, vh=vh):
            return ingest_record(c, org_id, connection_id=connection_id, entity="policy", source_key=f"notion:{p['id']}", entity_id="pol_refund",
                                 payload={"title": p["title"], "body": p["body"], "version_hash": vh, "auto_approve_cap_minor": p["auto_approve_cap_minor"]},
                                 valid_from=p["last_edited_time"], tx_from=utcnow(), trust_tier=1)
        changed += 0 if db.write(_do).deduped else 1
    return {"pages": len(client.fetch_policy_pages()), "new_versions": changed, "mode": client.mode}


def append_case_note(db: Database, org_id: str, client: NotionClient, page_id: str, text: str) -> dict:
    mf.assert_write_declared(db, org_id, "conn_notion", "append_case_note")  # C2
    return client.append_block(page_id, text)
