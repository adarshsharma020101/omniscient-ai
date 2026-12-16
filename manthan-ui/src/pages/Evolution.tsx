import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../authContext";

export default function Evolution() {
  const { me } = useAuth();
  const can = (p: string) => !!me?.permissions.includes(p);
  const [ev, setEv] = useState<any>(null), [tools, setTools] = useState<any[]>([]), [models, setModels] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  const load = () => Promise.all([api("/evolution"), api("/foundry/tools"), api("/models")]).then(([e, t, m]) => { setEv(e); setTools(t); setModels(m); }).catch((e) => setMsg(e.message));
  useEffect(() => { load(); }, []);
  const call = async (path: string, body?: unknown) => { setMsg(""); try { const r = await api(path, { method: "POST", body }); setMsg(JSON.stringify(r).slice(0, 300)); } catch (e: any) { setMsg(e.message); } await load(); };
  if (!ev) return <p className="muted">{msg || "Loading…"}</p>;
  return (
    <>
      <h2>Evolution Observatory &amp; Tool Foundry</h2>
      <div className="card">
        <h3>Kill switches (C10)</h3>
        {Object.entries(ev.switches).map(([k, v]: any) => (
          <div className="demo-row" key={k}><span>{k}</span>
            <span><span className={`pill ${v ? "bad" : "ok"}`}>{v ? "ON" : "off"}</span>
              {can("killswitch.set") && <button onClick={() => call(`/kill-switches/${k}`, { enabled: !v })}>{v ? "Turn off" : "Turn on"}</button>}</span></div>
        ))}
      </div>
      <div className="card">
        <div className="row"><h3>Sleep cycle</h3>{can("evolution.run") && <button onClick={() => call("/evolution/run-cycle")}>Run a cycle now</button>}</div>
        <p className="muted small">Swarm threshold: {ev.swarm_threshold} · Red-team: {ev.redteam.caught}/{ev.redteam.total} caught, {ev.redteam.false_positives.length} false positives. Variants must pass replay and red-team before a human can promote them.</p>
        <div className="scroll"><table><thead><tr><th>Arm</th><th>What</th><th>Δ replay</th><th>Red-team</th><th>Status</th><th></th></tr></thead><tbody>
          {ev.variants.map((v: any) => (
            <tr key={v.id}><td>{v.arm}</td><td>{v.description}</td><td>{v.replay_delta.toFixed(2)}</td><td>{v.redteam_pass ? "pass" : "fail"}</td><td><span className="pill">{v.status}</span></td>
              <td>{can("evolution.promote") && v.status === "gated_pass" && <button onClick={() => call(`/evolution/variants/${v.id}/promote`)}>Promote</button>}
                {can("evolution.promote") && v.status === "promoted" && <button onClick={() => call(`/evolution/variants/${v.id}/rollback`)}>Roll back</button>}</td></tr>
          ))}
        </tbody></table></div>
        <p className="muted small">Exploration (Thompson sampling): {ev.bandit.map((b: any) => `${b.arm} α${b.alpha}/β${b.beta}`).join(" · ") || "no data yet"}</p>
      </div>
      <div className="card">
        <div className="row"><h3>Compiled tools</h3>{can("foundry.manage") && <button onClick={() => call("/foundry/simulate-drift")}>Simulate API schema drift</button>}</div>
        {tools.length === 0 && <p className="muted">No tools yet. A tool is mined after 3 accepted episodes share a query shape; run a cycle.</p>}
        {tools.map((t) => <div className="demo-row" key={t.id}><span>{t.name} v{t.version} · support {t.support} · {t.deps.length} dependencies</span><span className={`pill ${t.status === "active" ? "ok" : "bad"}`}>{t.status}</span></div>)}
      </div>
      <div className="card">
        <h3>Model registry</h3>
        {models.length === 0 && <p className="muted">No models registered. Training is run offline (see training/README.md); a candidate needs 50 shadow cases before promotion.</p>}
        {models.map((m) => <div className="demo-row" key={m.id}><span>{m.name} ({m.role}) · shadow {m.shadow_cases}</span><span><span className="pill">{m.status}</span>{can("models.manage") && m.status === "candidate" && <button onClick={() => call(`/models/${m.id}/promote`)}>Promote</button>}</span></div>)}
      </div>
      {msg && <p className="muted small">{msg}</p>}
    </>
  );
}
