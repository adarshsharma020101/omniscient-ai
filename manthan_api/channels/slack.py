"""Slack transport: Socket Mode (default, no public URL) or signed HTTP Events API. Block Kit approval cards.
NOTE: the Socket Mode loop is implemented against Slack's documented protocol but has not been exercised against a live workspace."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs

import httpx

from .commands import ChannelCommandService, Reply


def verify_signature(signing_secret: str, timestamp: str, body: bytes, signature: str, now: float | None = None) -> bool:
    try:
        if abs((now or time.time()) - int(timestamp)) > 300:  # replay window
            return False
    except ValueError:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def approval_card(intent_id: str, summary: str, risk_class: str) -> list[dict]:
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*Approval needed (Class {risk_class})*\n{summary}"}},
        {"type": "actions", "elements": [
            {"type": "button", "text": {"type": "plain_text", "text": "Approve"}, "style": "primary", "action_id": "omni_approve", "value": intent_id},
            {"type": "button", "text": {"type": "plain_text", "text": "Deny"}, "style": "danger", "action_id": "omni_deny", "value": intent_id}]},
    ]


def to_blocks(reply: Reply) -> list[dict]:
    blocks: list[dict] = [{"type": "section", "text": {"type": "mrkdwn", "text": reply.text[:2900]}}]
    if reply.buttons:
        blocks.append({"type": "actions", "elements": [
            {"type": "button", "text": {"type": "plain_text", "text": b["text"][:30]}, "action_id": f"omni_cmd_{i}", "value": b["data"][:200]}
            for i, b in enumerate(reply.buttons[:5])]})
    return blocks


class SlackApp:
    def __init__(self, service: ChannelCommandService, bot_token: str = "", app_token: str = "",
                 transport: httpx.BaseTransport | None = None) -> None:
        self.service, self.bot, self.app_token = service, bot_token, app_token
        self.http = httpx.Client(transport=transport, timeout=20.0)

    def handle_slash(self, form: dict[str, str]) -> dict:
        r = self.service.handle("slack", form["user_id"], form.get("channel_id", ""), form.get("text", ""),
                                team=form.get("team_id"), private=form.get("channel_name") == "directmessage")
        return {"response_type": "ephemeral", "text": r.text, "blocks": to_blocks(r)}

    def handle_event(self, event: dict) -> Reply | None:
        if event.get("type") in ("app_mention", "message") and not event.get("bot_id") and "text" in event:
            return self.service.handle("slack", event["user"], event.get("channel", ""), event["text"], private=event.get("channel_type") == "im")
        return None

    def post(self, channel: str, reply: Reply) -> None:
        r = self.http.post("https://slack.com/api/chat.postMessage", headers={"Authorization": f"Bearer {self.bot}"},
                           json={"channel": channel, "text": reply.text, "blocks": to_blocks(reply)})
        r.raise_for_status()

    def handle_http(self, headers: dict[str, str], body: bytes, signing_secret: str) -> tuple[int, dict]:
        h = {k.lower(): v for k, v in headers.items()}
        if not verify_signature(signing_secret, h.get("x-slack-request-timestamp", ""), body, h.get("x-slack-signature", "")):
            return 401, {"error": "bad signature"}
        if h.get("content-type", "").startswith("application/x-www-form-urlencoded"):
            form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
            return 200, self.handle_slash(form)
        payload = json.loads(body)
        if payload.get("type") == "url_verification":
            return 200, {"challenge": payload["challenge"]}
        reply = self.handle_event(payload.get("event", {}))
        if reply:
            self.post(payload["event"]["channel"], reply)
        return 200, {}

    async def run_socket_mode(self) -> None:  # pragma: no cover - needs a live Slack workspace
        import websockets
        while True:
            r = self.http.post("https://slack.com/api/apps.connections.open", headers={"Authorization": f"Bearer {self.app_token}"})
            url = r.json()["url"]
            async with websockets.connect(url) as ws:
                async for raw in ws:
                    env = json.loads(raw)
                    if "envelope_id" not in env:
                        continue
                    payload = env.get("payload", {})
                    ack: dict = {"envelope_id": env["envelope_id"]}
                    if env["type"] == "slash_commands":
                        ack["payload"] = self.handle_slash(payload)
                    elif env["type"] == "events_api":
                        reply = self.handle_event(payload.get("event", {}))
                        if reply:
                            self.post(payload["event"]["channel"], reply)
                    await ws.send(json.dumps(ack))
