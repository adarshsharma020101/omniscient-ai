"""ChannelCommandService: one command engine for Telegram, Slack and any future channel (spec 7.4).
Same RBAC as the web API: a linked chat acts as the linked user with that user's role. Linking is single-step
(a one-time code generated from an authenticated web session); no extra factor is required."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from manthan_agent.analysis import analyze
from manthan_agent.system_one import system_one_for_profile

from ..act import intents
from ..act.receipt import verify_receipt
from ..auth.core import AuthError, RequestContext
from ..config import Settings
from ..db import audit
from ..db.core import Database
from ..mirror import mirror
from ..util import iso, new_id, sha256_hex, utcnow

PROVIDERS = ("telegram", "slack")
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I


@dataclass
class Reply:
    text: str
    buttons: list[dict] = field(default_factory=list)  # [{"text":..., "data":"/case abc"}]


def money(minor: int, cur: str) -> str:
    return f"{minor / 100:,.2f} {cur}"


class ChannelCommandService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db, self.s = db, settings

    # ---------- linking ----------
    def create_link_code(self, ctx: RequestContext, provider: str) -> dict:
        if provider not in PROVIDERS:
            raise AuthError("Unknown provider", 400)
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
        exp = iso(datetime.now(timezone.utc) + timedelta(minutes=10))

        def _do(c: sqlite3.Connection):
            c.execute("INSERT INTO link_challenges(id, org_id, user_id, provider, code_hash, expires_at) VALUES (?,?,?,?,?,?)",
                      (new_id("lc_"), ctx.org_id, ctx.user_id, provider, sha256_hex(code), exp))
            audit.append(c, ctx.org_id, "user", ctx.user_id, "channel.link_code_created", {"provider": provider})
        self.db.write(_do)
        return {"code": code, "expires_at": exp, "provider": provider}

    def _link(self, provider: str, ext_user: str, chat_id: str, team: str | None, code: str, private: bool) -> Reply:
        if not private:
            return Reply("For safety, link your account in a private chat with the bot.")
        code = code.strip().upper()

        def _do(c: sqlite3.Connection):
            ch = c.execute("SELECT * FROM link_challenges WHERE code_hash=? AND provider=? AND consumed_at IS NULL AND expires_at>?",
                           (sha256_hex(code), provider, utcnow())).fetchone()
            if not ch:
                return None
            c.execute("UPDATE channel_links SET revoked_at=? WHERE provider=? AND external_user_id=? AND revoked_at IS NULL", (utcnow(), provider, ext_user))
            c.execute("UPDATE link_challenges SET consumed_at=? WHERE id=?", (utcnow(), ch["id"]))
            c.execute("INSERT INTO channel_links(id, org_id, user_id, provider, external_user_id, external_team_id, chat_id, linked_at) VALUES (?,?,?,?,?,?,?,?)",
                      (new_id("cl_"), ch["org_id"], ch["user_id"], provider, ext_user, team, chat_id, utcnow()))
            audit.append(c, ch["org_id"], "user", ch["user_id"], "channel.linked", {"provider": provider})
            return ch["user_id"]
        uid = self.db.write(_do)
        if not uid:
            return Reply("That code is invalid, expired or already used. Generate a new one in the web app (Settings).")
        with self.db.read() as c:
            u = c.execute("SELECT u.name, m.role FROM users u JOIN memberships m ON m.user_id=u.id WHERE u.id=?", (uid,)).fetchone()
        return Reply(f"Linked to {u['name']} ({u['role']}). Try /cases or /help.")

    def _ctx(self, provider: str, ext_user: str) -> RequestContext | None:
        with self.db.read() as c:
            r = c.execute("SELECT l.org_id, l.user_id, m.role, u.email FROM channel_links l JOIN memberships m ON m.org_id=l.org_id AND m.user_id=l.user_id "
                          "JOIN users u ON u.id=l.user_id WHERE l.provider=? AND l.external_user_id=? AND l.revoked_at IS NULL AND u.disabled_at IS NULL",
                          (provider, ext_user)).fetchone()
        return RequestContext(r["org_id"], r["user_id"], r["role"], f"channel:{provider}", r["email"]) if r else None

    # ---------- dispatch ----------
    def handle(self, provider: str, ext_user: str, chat_id: str, text: str, *, team: str | None = None, private: bool = True) -> Reply:
        text = re.sub(r"<@[A-Z0-9]+>", "", text or "").strip()
        m = re.match(r"^/?(\w+)(?:@\w+)?\s*(.*)$", text, re.S)
        if not m:
            return Reply("Send /help for commands.")
        cmd, arg = m.group(1).lower(), m.group(2).strip()
        if cmd in ("start", "link"):
            if arg:
                return self._link(provider, ext_user, chat_id, team, arg, private)
            return Reply("Welcome to OmniScient AI. In the web app open Settings, press Link " + provider.title() + ", then send /link <CODE> here.")
        ctx = self._ctx(provider, ext_user)
        if cmd == "help":
            return Reply(HELP)
        if not ctx:
            return Reply("This chat is not linked. Generate a code in the web app (Settings) and send /link <CODE>.")
        if cmd == "unlink":
            self.db.write(lambda c: c.execute("UPDATE channel_links SET revoked_at=? WHERE provider=? AND external_user_id=? AND revoked_at IS NULL",
                                              (utcnow(), provider, ext_user)))
            return Reply("Unlinked.")
        fn = getattr(self, f"cmd_{cmd}", None)
        if not fn:
            return Reply(f"Unknown command /{cmd}. Send /help.")
        try:
            return fn(ctx, arg)
        except AuthError as e:
            return Reply(f"Not allowed: {e}")
        except KeyError:
            return Reply("I could not find that id.")

    # ---------- helpers ----------
    def _need(self, ctx: RequestContext, perm: str) -> None:
        if not ctx.can(perm):
            raise AuthError(f"role '{ctx.role}' lacks '{perm}'")

    def _case_id(self, ctx: RequestContext, arg: str) -> str:
        with self.db.read() as c:
            if arg:
                r = c.execute("SELECT id FROM cases WHERE org_id=? AND (id=? OR id LIKE ?)", (ctx.org_id, arg, arg + "%")).fetchone()
            else:
                r = c.execute("SELECT id FROM cases WHERE org_id=? ORDER BY created_at DESC LIMIT 1", (ctx.org_id,)).fetchone()
        if not r:
            raise KeyError(arg)
        return r["id"]

    def _analysis(self, ctx: RequestContext, arg: str) -> dict:
        self._need(ctx, "cases.read")
        return analyze(self.db, ctx.org_id, self._case_id(ctx, arg), system_one=system_one_for_profile(self.s.profile), profile=self.s.profile)

    # ---------- commands ----------
    def cmd_status(self, ctx, arg):
        self._need(ctx, "cases.read")
        with self.db.read() as c:
            n = c.execute("SELECT count(*) FROM cases WHERE org_id=?", (ctx.org_id,)).fetchone()[0]
            p = c.execute("SELECT count(*) FROM intent WHERE org_id=? AND status='pending_approval'", (ctx.org_id,)).fetchone()[0]
        return Reply(f"{n} case(s), {p} awaiting approval. You are {ctx.email} ({ctx.role}).")

    def cmd_cases(self, ctx, arg):
        self._need(ctx, "cases.read")
        with self.db.read() as c:
            rows = c.execute("SELECT id, title, status, amount_minor, currency FROM cases WHERE org_id=? ORDER BY created_at DESC LIMIT 8", (ctx.org_id,)).fetchall()
        return Reply("\n".join(f"{r['id']}: {r['title']} [{r['status']}] {money(r['amount_minor'], r['currency'])}" for r in rows) or "No cases.",
                     [{"text": r["id"][:24], "data": f"/case {r['id']}"} for r in rows])

    def cmd_case(self, ctx, arg):
        a = self._analysis(ctx, arg)
        r = a["recommendation"]
        return Reply(f"{a['case']['title']}\nRecommendation: {r['action']} {money(r['amount_minor'], r['currency'])} (Class {r['risk_class']})\n"
                     f"Route: {a['route']} · T0 preview: {a['t0']['verdict']}\nAs of valid {a['valid_at'][:10]} / known {a['known_at'][:10]}",
                     [{"text": "Why", "data": f"/why {a['case']['id']}"}, {"text": "Doubts", "data": f"/doubt {a['case']['id']}"},
                      {"text": "Evidence", "data": f"/evidence {a['case']['id']}"}])

    def cmd_investigate(self, ctx, arg):
        self._need(ctx, "cases.read")
        a = self._analysis(ctx, arg)
        out = [f"Investigated {a['case']['id']} via {a['route']} (complexity {a['complexity']}, System One: {a['system_one']['backend']})."]
        if a["swarm"]:
            out.append(f"Swarm: {len(a['swarm']['support'])} supporting argument(s), {len(a['swarm']['challenge'])} objection(s), "
                       f"{len(a['swarm']['unresolved_blocking'])} blocking.")
        out.append("Recommendation: " + a["recommendation"]["basis"])
        return Reply("\n".join(out))

    def cmd_evidence(self, ctx, arg):
        a = self._analysis(ctx, arg)
        lines = [f"tier {e['trust_tier']} {e['speaker_role']}: \"{e['text'][:120]}\" [{e['snapshot_sha'][:10]}]" for e in a["evidence"]]
        return Reply("\n".join(lines) or "No evidence known yet.")

    def cmd_timeline(self, ctx, arg):
        self._need(ctx, "cases.read")
        cid = self._case_id(ctx, arg)
        with self.db.read() as c:
            rows = c.execute("SELECT kind, at FROM case_event WHERE org_id=? AND case_id=? ORDER BY at", (ctx.org_id, cid)).fetchall()
            evs = c.execute("SELECT kind, at FROM audit_event WHERE org_id=? AND payload_json LIKE ? ORDER BY seq", (ctx.org_id, f'%"{cid}"%')).fetchall()
        return Reply("\n".join(f"{r['at'][:19]} {r['kind']}" for r in [*rows, *evs]) or "No events.")

    def cmd_why(self, ctx, arg):
        a = self._analysis(ctx, arg)
        return Reply("\n".join(f"- {c['text']} [{', '.join(x[:8] for x in c['citations'])}]" for c in a["claims"]))

    def cmd_doubt(self, ctx, arg):
        a = self._analysis(ctx, arg)
        return Reply("What I do not know:\n" + "\n".join(f"{'⛔' if d['blocking'] else '•'} {d['text']}" for d in a["doubts"]))

    def cmd_memory(self, ctx, arg):
        self._need(ctx, "memory.read")
        a = self._analysis(ctx, arg)
        f = a["facts"]
        return Reply(f"Payment: {f['payment'] and f['payment']['source_key']} {f['payment'] and money(f['payment']['amount_minor'], f['payment']['currency'])}\n"
                     f"Policy: {f['policy'] and f['policy']['version_hash']}\nEvidence items: {len(a['evidence'])}; quarantined: {a['quarantined_count']}")

    def cmd_self(self, ctx, arg):
        self._need(ctx, "memory.read")
        m = mirror.metrics(self.db, ctx.org_id)
        b = "n/a" if m["brier"] is None else f"{m['brier']:.3f}"
        return Reply(f"Resolved predictions: {m['n']} · Brier {b} · ECE {m['ece'] if m['ece'] is None else round(m['ece'], 3)}")

    def cmd_capabilities(self, ctx, arg):
        self._need(ctx, "memory.read")
        with self.db.read() as c:
            rows = c.execute("SELECT capability, n_resolved, autonomy_level FROM self_capability WHERE org_id=?", (ctx.org_id,)).fetchall()
        return Reply("\n".join(f"{r['capability']}: L{r['autonomy_level']} (n={r['n_resolved']})" for r in rows) or "None yet.")

    def cmd_needs(self, ctx, arg):
        self._need(ctx, "memory.read")
        with self.db.read() as c:
            rows = c.execute("SELECT description FROM self_gap WHERE org_id=? ORDER BY severity DESC", (ctx.org_id,)).fetchall()
        return Reply("\n".join("• " + r["description"] for r in rows) or "No known gaps.")

    def cmd_evolution(self, ctx, arg):
        self._need(ctx, "memory.read")
        with self.db.read() as c:
            rows = c.execute("SELECT arm, description, status FROM self_variant WHERE org_id=? ORDER BY created_at DESC LIMIT 5", (ctx.org_id,)).fetchall()
        return Reply("\n".join(f"{r['arm']}: {r['description']} [{r['status']}]" for r in rows) or "No variants yet.")

    def cmd_tools(self, ctx, arg):
        self._need(ctx, "memory.read")
        with self.db.read() as c:
            rows = c.execute("SELECT name, version, status, support FROM self_tool WHERE org_id=? AND status!='retired'", (ctx.org_id,)).fetchall()
        return Reply("\n".join(f"{r['name']} v{r['version']} [{r['status']}] support={r['support']}" for r in rows) or "No tools yet.")

    def cmd_approvals(self, ctx, arg):
        self._need(ctx, "cases.read")
        with self.db.read() as c:
            rows = c.execute("SELECT id, action, amount_minor, currency, risk_class FROM intent WHERE org_id=? AND status='pending_approval'", (ctx.org_id,)).fetchall()
        return Reply("\n".join(f"{r['id']}: {r['action']} {money(r['amount_minor'], r['currency'])} (Class {r['risk_class']})" for r in rows) or "Nothing pending.",
                     [b for r in rows for b in ({"text": f"Approve {r['id'][-6:]}", "data": f"/approve {r['id']}"}, {"text": "Deny", "data": f"/deny {r['id']}"})])

    def cmd_approve(self, ctx, arg):
        r = intents.decide(self.db, ctx, arg, "approve")
        return Reply(f"Intent {arg}: {r['status']}.")

    def cmd_deny(self, ctx, arg):
        r = intents.decide(self.db, ctx, arg, "deny")
        return Reply(f"Intent {arg}: {r['status']}.")

    def cmd_receipt(self, ctx, arg):
        self._need(ctx, "receipts.read")
        with self.db.read() as c:
            r = c.execute("SELECT id, blob_sha, receipt_hash FROM decision_receipt WHERE org_id=? AND (id=? OR case_id=?) ORDER BY created_at DESC LIMIT 1",
                          (ctx.org_id, arg, arg or "")).fetchone()
        if not r:
            raise KeyError(arg)
        v = verify_receipt(json.loads(self.db.blobs.get(r["blob_sha"])))
        return Reply(f"Receipt {r['id']} hash {r['receipt_hash'][:16]}… verification: {'VALID' if v['valid'] else 'INVALID'} "
                     f"({sum(c['ok'] for c in v['checks'])}/{len(v['checks'])} checks).")


HELP = ("/status /cases /case <id> /investigate <id> /evidence <id> /timeline <id> /why <id> /doubt <id> /memory <id>\n"
        "/self /capabilities /needs /evolution /tools /approvals /approve <intent> /deny <intent> /receipt <id>\n"
        "/link <CODE> /unlink /help")
