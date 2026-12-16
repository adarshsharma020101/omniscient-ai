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
      <p className="muted small">Telegram/Slack linking, PayPal and Notion settings arrive in milestones M5 and M6.</p>
    </>
  );
}
