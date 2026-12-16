"""Telegram transport: getUpdates long polling (default; needs no public URL) or webhook with secret-token check."""
from __future__ import annotations

import hmac
import os
import time

import httpx

from .commands import ChannelCommandService, Reply


class TelegramBot:
    def __init__(self, service: ChannelCommandService, token: str | None = None, transport: httpx.BaseTransport | None = None,
                 base: str = "https://api.telegram.org") -> None:
        self.service = service
        self.token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.http = httpx.Client(transport=transport, timeout=40.0)
        self.base = f"{base}/bot{self.token}"

    def _call(self, method: str, **payload) -> dict:
        r = self.http.post(f"{self.base}/{method}", json=payload)
        r.raise_for_status()
        return r.json()

    def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict]:
        return self._call("getUpdates", offset=offset, timeout=timeout, allowed_updates=["message", "callback_query"])["result"]

    def send(self, chat_id: int | str, reply: Reply) -> None:
        payload: dict = {"chat_id": chat_id, "text": reply.text[:4000]}
        if reply.buttons:
            payload["reply_markup"] = {"inline_keyboard": [[{"text": b["text"][:30], "callback_data": b["data"][:64]}] for b in reply.buttons[:8]]}
        self._call("sendMessage", **payload)

    def handle_update(self, u: dict) -> bool:
        if "callback_query" in u:
            q = u["callback_query"]
            chat = q["message"]["chat"]
            reply = self.service.handle("telegram", str(q["from"]["id"]), str(chat["id"]), q.get("data", ""), private=chat.get("type") == "private")
            self._call("answerCallbackQuery", callback_query_id=q["id"])
            self.send(chat["id"], reply)
            return True
        msg = u.get("message")
        if not msg or "text" not in msg:
            return False
        chat = msg["chat"]
        reply = self.service.handle("telegram", str(msg["from"]["id"]), str(chat["id"]), msg["text"], private=chat.get("type") == "private")
        self.send(chat["id"], reply)
        return True

    def poll_once(self, offset: int | None = None) -> int | None:
        for u in self.get_updates(offset):
            self.handle_update(u)
            offset = u["update_id"] + 1
        return offset

    def run_forever(self) -> None:
        offset = None
        while True:
            try:
                offset = self.poll_once(offset)
            except httpx.HTTPError:
                time.sleep(3)


def verify_webhook_secret(header_value: str | None, expected: str) -> bool:
    return bool(header_value) and bool(expected) and hmac.compare_digest(header_value, expected)
