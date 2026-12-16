import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../authContext";

const f = (x: number | null) => (x === null || x === undefined ? "n/a" : x.toFixed(3));

export default function Mirror() {
  const { me } = useAuth();
  const [m, setM] = useState<any>(null);
  const [err, setErr] = useState("");
  const load = () => api("/mirror").then(setM).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const demo = async () => { try { await api("/mirror/demo-outcomes", { method: "POST", body: { n: 20 } }); await load(); } catch (e: any) { setErr(e.message); } };
  if (!m) return <p className={err ? "error" : "muted"}>{err || "Loading…"}</p>;
  return (
    <>
      <h2>Mirror: calibration and earned autonomy</h2>
      <div className="grid2">
        <div className="card"><h3>All resolved predictions</h3><p>n = {m.metrics.n} · Brier {f(m.metrics.brier)} · ECE {f(m.metrics.ece)} · AUROC {f(m.metrics.auroc)}</p>
          <p className="muted small">{m.metrics.demo_fixture_n} of these are labelled <code>demo_fixture</code>.</p></div>
        <div className="card"><h3>Live outcomes only</h3><p>n = {m.metrics_live_only.n} · Brier {f(m.metrics_live_only.brier)}</p>
          <p className="muted small">Autonomy {m.frozen ? <span className="pill bad">frozen</span> : <span className="pill ok">active</span>}</p></div>
      </div>
      <div className="card">
        <h3>Capabilities</h3>
        {m.capabilities.length === 0 && <p className="muted">No resolved outcomes yet, so every capability sits at level 0.</p>}
        {m.capabilities.map((c: any) => (
          <div key={c.id} className="demo-row"><span>{c.capability} · n={c.n_resolved} · Brier {f(c.brier)}</span><span className="pill">Level {c.autonomy_level}</span></div>
        ))}
        <p className="muted small">{m.rules}. Levels are computed from outcomes; there is no endpoint that sets one.</p>
        {me?.permissions.includes("mirror.demo") && <button onClick={demo}>Simulate 20 resolved outcomes (demo data, labelled)</button>}
        {err && <p className="error">{err}</p>}
      </div>
      <div className="card"><h3>Recent predictions</h3><div className="scroll"><table><thead><tr><th>When</th><th>Question</th><th>p</th><th>Outcome</th><th>Source</th></tr></thead><tbody>
        {m.recent.map((p: any) => <tr key={p.id}><td>{p.created_at.slice(0, 19)}</td><td>{p.question}</td><td>{p.p.toFixed(2)}</td><td>{p.outcome ?? "…"}</td><td>{p.source}</td></tr>)}
      </tbody></table></div></div>
    </>
  );
}
