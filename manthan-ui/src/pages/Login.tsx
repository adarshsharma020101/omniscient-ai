import { useEffect, useState, type FormEvent } from "react";
import { api, type Me } from "../api";
import { useAuth } from "../authContext";

type Demo = { name: string; email: string; password: string; role: string };

export default function Login() {
  const { setMe } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [org, setOrg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState<Demo[]>([]);

  useEffect(() => { api<Demo[]>("/demo/credentials").then(setDemo).catch(() => setDemo([])); }, []);

  async function signIn(e: string, p: string) {
    setErr(""); setBusy(true);
    try {
      await api("/auth/login", { method: "POST", body: { email: e, password: p } });
      setMe(await api<Me>("/auth/me"));
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (mode === "login") return signIn(email, password);
    setErr(""); setBusy(true);
    try {
      await api("/auth/register", { method: "POST", body: { email, name, password, org_name: org || "My Organization" } });
      await signIn(email, password);
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  }

  return (
    <div className="center">
      <div className="card login">
        <h1>OmniScient<span> AI</span></h1>
        <p className="muted">Decision Time Machine for revenue operations</p>
        <form onSubmit={submit}>
          {mode === "register" && (<>
            <label>Your name<input value={name} onChange={(e) => setName(e.target.value)} required /></label>
            <label>Organization<input value={org} onChange={(e) => setOrg(e.target.value)} placeholder="My Organization" /></label>
          </>)}
          <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" /></label>
          <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={mode === "register" ? 10 : 1} autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>
          {err && <p className="error" role="alert">{err}</p>}
          <button className="primary" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button>
        </form>
        <button className="link" onClick={() => { setMode(mode === "login" ? "register" : "login"); setErr(""); }}>
          {mode === "login" ? "New here? Create an organization" : "Have an account? Sign in"}
        </button>
        {demo.length > 0 && mode === "login" && (
          <div className="demo">
            <h3>Demo accounts <small>(profile: demo)</small></h3>
            {demo.map((d) => (
              <div className="demo-row" key={d.email}>
                <span><strong>{d.name}</strong> <em>{d.role}</em><br /><code>{d.email}</code></span>
                <span>
                  <button onClick={() => { setEmail(d.email); setPassword(d.password); }}>Fill</button>
                  <button onClick={() => signIn(d.email, d.password)} disabled={busy}>Sign in</button>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
