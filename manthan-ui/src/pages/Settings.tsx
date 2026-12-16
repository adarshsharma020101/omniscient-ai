import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../authContext";

type Sess = { id: string; created_at: string; last_used_at: string; revoked_at: string | null; ip: string | null; current: boolean };
type U = { id: string; email: string; name: string; role: string };

export default function Settings() {
  const { me } = useAuth();
  const [sessions, setSessions] = useState<Sess[]>([]);
  const [users, setUsers] = useState<U[]>([]);
  const [dbs, setDbs] = useState<Record<string, unknown> | null>(null);
  const load = () => {
    api<Sess[]>("/auth/sessions").then(setSessions);
    if (me?.permissions.includes("users.manage")) api<U[]>("/admin/users").then(setUsers);
    if (me?.permissions.includes("db.admin")) api("/admin/db-status").then(setDbs);
  };
  useEffect(load, [me]);
  const revoke = async (id: string) => { await api(`/auth/sessions/${id}`, { method: "DELETE" }); load(); };

  return (
    <>
      <h2>Settings</h2>
      <div className="card"><h3>Your account</h3><p>{me?.name} · {me?.email} · <span className="pill">{me?.role}</span></p>
        <p className="muted small">Permissions: {me?.permissions.join(", ")}</p></div>
      <div className="card"><h3>Active sessions</h3>
        <table><thead><tr><th>Started</th><th>Last used</th><th>IP</th><th /></tr></thead><tbody>
          {sessions.filter((s) => !s.revoked_at).map((s) => (
            <tr key={s.id}><td>{s.created_at.slice(0, 19)}</td><td>{s.last_used_at.slice(0, 19)}</td><td>{s.ip}</td>
              <td>{s.current ? <span className="pill">this device</span> : <button onClick={() => revoke(s.id)}>Revoke</button>}</td></tr>
          ))}</tbody></table></div>
      {users.length > 0 && <div className="card"><h3>Users</h3><table><thead><tr><th>Name</th><th>Email</th><th>Role</th></tr></thead><tbody>
        {users.map((u) => <tr key={u.id}><td>{u.name}</td><td>{u.email}</td><td>{u.role}</td></tr>)}</tbody></table></div>}
      {dbs && <div className="card"><h3>Database</h3><pre className="json">{JSON.stringify(dbs, null, 2)}</pre></div>}
      <Channels />
    </>
  );
}

function Channels() {
  const [code, setCode] = useState<{ code: string; expires_at: string; provider: string } | null>(null);
  const [links, setLinks] = useState<any[]>([]);
  const [chat, setChat] = useState<{ who: string; text: string }[]>([]);
  const [text, setText] = useState("/cases");
  const [provider, setProvider] = useState("telegram");
  const [ext] = useState("web-sim-" + Math.floor(Math.random() * 1e6));
  const load = () => api("/channels/links").then(setLinks).catch(() => {});
  useEffect(() => { load(); }, []);
  const gen = async (p: string) => { setProvider(p); setCode(await api(`/channels/${p}/link-code`, { method: "POST" })); };
  const send = async (t: string) => {
    setChat((c) => [...c, { who: "you", text: t }]);
    try { const r = await api("/channels/simulate", { method: "POST", body: { provider, external_user_id: ext, text: t } }); setChat((c) => [...c, { who: "bot", text: r.text }]); load(); }
    catch (e: any) { setChat((c) => [...c, { who: "bot", text: "(error) " + e.message }]); }
  };
  const unlink = async (id: string) => { await api(`/channels/links/${id}`, { method: "DELETE" }); load(); };
  return (
    <>
      <div className="card"><h3>Telegram &amp; Slack</h3>
        <p className="muted small">Generate a one-time code (valid 10 minutes), then send <code>/link CODE</code> to the bot in a private chat. Chat actions use your role&apos;s permissions.</p>
        <button onClick={() => gen("telegram")}>Link Telegram</button><button onClick={() => gen("slack")}>Link Slack</button>
        {code && <p>Code for {code.provider}: <code style={{ fontSize: 20 }}>{code.code}</code> <span className="muted small">expires {code.expires_at.slice(11, 19)} UTC</span></p>}
        {links.filter((l) => !l.revoked_at).map((l) => <div className="demo-row" key={l.id}><span>{l.provider} · {l.external_user_id}</span><button onClick={() => unlink(l.id)}>Unlink</button></div>)}
      </div>
      <div className="card"><h3>Chat simulator (demo)</h3>
        <p className="muted small">Runs the same command service the real bots use, with no network. Use the code above: <code>/link CODE</code>.</p>
        <div className="json" style={{ maxHeight: 220 }}>{chat.map((m, i) => <div key={i}><strong>{m.who}:</strong> <span style={{ whiteSpace: "pre-wrap" }}>{m.text}</span></div>)}{chat.length === 0 && <span className="muted">No messages yet.</span>}</div>
        <div className="row"><input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { send(text); } }} /><button onClick={() => send(text)}>Send</button></div>
      </div>
    </>
  );
}
