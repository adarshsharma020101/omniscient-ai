import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, money } from "../api";
import { useAuth } from "../authContext";

const DAY0 = Date.UTC(2026, 10, 1); // seeded timeline: Day 0 = 2026-11-01
const iso = (d: number) => new Date(DAY0 + d * 86400000).toISOString().replace(".000Z", ".000000Z");

export default function CaseDetail() {
  const { id = "" } = useParams();
  const { me } = useAuth();
  const [vDay, setV] = useState(5), [kDay, setK] = useState(5);
  const [a, setA] = useState<any>(null);
  const [err, setErr] = useState("");
  const [prop, setProp] = useState<any>(null);
  const [intent, setIntent] = useState<any>(null);
  const [branch, setBranch] = useState<any>(null);
  const [cfText, setCfText] = useState("Delivery lead: 9 of the 12 contracted deliverables shipped; 3 were never delivered.");
  const [busy, setBusy] = useState(false);
  const can = (p: string) => !!me?.permissions.includes(p);

  const load = useCallback(() => {
    setErr("");
    api(`/cases/${id}/analysis?valid_at=${encodeURIComponent(iso(vDay))}&known_at=${encodeURIComponent(iso(kDay))}`).then(setA).catch((e) => setErr(e.message));
  }, [id, vDay, kDay]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { api(`/cases/${id}`).then((c: any) => { const d = Math.round((Date.parse(c.valid_at) - DAY0) / 86400000); setV(d); setK(d); }).catch(() => {}); }, [id]);

  const refreshIntent = async (iid: string) => setIntent(await api(`/intents/${iid}`));
  const act = async (fn: () => Promise<unknown>) => { setBusy(true); setErr(""); try { await fn(); } catch (e: any) { setErr(e.message); } finally { setBusy(false); } };

  const propose = () => act(async () => { const r = await api(`/cases/${id}/propose`, { method: "POST" }); setProp(r); await refreshIntent(r.intent_id); });
  const decide = (d: string) => act(async () => { await api(`/intents/${intent.id}/${d}`, { method: "POST" }); await refreshIntent(intent.id); });
  const runActor = () => act(async () => { await api("/actor/run-once", { method: "POST" }); await refreshIntent(intent.id); });
  const compare = () => act(async () => setBranch(await api(`/cases/${id}/branches`, { method: "POST", body: { name: "counterfactual", overrides: { add_evidence: [{ text: cfText, trust_tier: 2, speaker_role: "teammate" }] } } })));

  if (err && !a) return <p className="error">{err}</p>;
  if (!a) return <p className="muted">Loading…</p>;
  const r = a.recommendation;
  return (
    <>
      <p><Link to="/cases">← Cases</Link></p>
      <h2>{a.case.title}</h2>
      <div className="card">
        <h3>Time Machine</h3>
        <div className="sliders">
          <label>Valid time (when it was true): Day {vDay}<input type="range" min={0} max={12} value={vDay} onChange={(e) => setV(+e.target.value)} /></label>
          <label>Known time (what we knew): Day {kDay}<input type="range" min={0} max={12} value={kDay} onChange={(e) => setK(+e.target.value)} /></label>
        </div>
        <p className="muted small">Moving the known-time slider back removes late-arriving facts from the brief.</p>
      </div>

      <div className="card">
        <div className="row"><h3>Recommendation</h3><span className="pill">Class {r.risk_class}</span></div>
        <p><strong>{r.action.replace(/_/g, " ")}</strong> {r.amount_minor > 0 && <>· {money(r.amount_minor, r.currency)}</>}</p>
        <p className="muted">{r.basis}</p>
        {a.arithmetic && <p className="muted small">Arithmetic: <code>{a.arithmetic.formula}</code> = {a.arithmetic.amount} × {a.arithmetic.undelivered}/{a.arithmetic.total} = {a.arithmetic.result} minor units</p>}
        <p className="muted small">Route: {a.route} (complexity {a.complexity.toFixed(2)}) · System One: {a.system_one.backend} · T0 preview: <span className={`pill ${a.t0.verdict === "approve" ? "ok" : "bad"}`}>{a.t0.verdict}</span></p>
      </div>

      <div className="card">
        <h3>Cited brief</h3>
        {a.claims.map((c: any) => (
          <blockquote key={c.id}>{c.text}<footer>{c.citations.map((s: string) => s.slice(0, 10)).join(", ")}</footer></blockquote>
        ))}
      </div>

      <div className="card">
        <h3>What I do not know</h3>
        {a.doubts.length === 0 && <p className="muted">No open doubts at this point in time.</p>}
        {a.doubts.map((d: any, i: number) => <div key={i} className={`doubt ${d.blocking ? "blocking" : ""}`}>{d.blocking ? "Blocking: " : ""}{d.text}</div>)}
        {a.frame.missing_slots.length > 0 && <p className="muted small">Missing evidence slots: {a.frame.missing_slots.join(", ")}</p>}
      </div>

      {a.swarm && (
        <div className="grid2">
          <div className="card"><h3>Support lane</h3>{a.swarm.support.map((s: any, i: number) => <p key={i} className="small">{s.argument}</p>)}</div>
          <div className="card"><h3>Challenge lane</h3>{a.swarm.challenge.map((s: any, i: number) => <p key={i} className="small">{s.blocking ? "⛔ " : ""}{s.objection}</p>)}</div>
        </div>
      )}

      <div className="card">
        <h3>Dispute Twin (expected value)</h3>
        <div className="scroll"><table><thead><tr><th>Option</th><th>Eligible</th><th>EV</th><th>Note</th></tr></thead><tbody>
          {a.twin.options.map((o: any) => (
            <tr key={o.option}><td>{o.option === a.twin.best_option ? "★ " : ""}{o.option}</td><td>{o.eligible ? "yes" : "no"}</td><td>{money(o.ev_minor, r.currency)}</td><td className="muted">{o.note}</td></tr>
          ))}
        </tbody></table></div>
        {a.twin.missing_evidence_sets?.length > 0 && <p className="muted small">Evidence that would unlock more options: {JSON.stringify(a.twin.missing_evidence_sets)}</p>}
      </div>

      <div className="card cf">
        <h3>Counterfactual Lab</h3>
        <p className="muted small">Adds hypothetical tier-2 evidence in a branch. Branch evidence is marked synthetic and can never back a real payout.</p>
        <textarea rows={2} value={cfText} onChange={(e) => setCfText(e.target.value)} />
        <button onClick={compare} disabled={busy}>Compare branch with baseline</button>
        {branch && (
          <div>
            <p>Baseline: <strong>{branch.baseline.recommendation.action}</strong> → Branch: <strong>{branch.branch.recommendation.action} {branch.branch.recommendation.amount_minor > 0 && money(branch.branch.recommendation.amount_minor, r.currency)}</strong></p>
            <p className="muted small">Best EV change: {money(branch.best_ev_delta_minor, r.currency)} · eligibility flips: {Object.keys(branch.flipped).join(", ") || "none"}</p>
          </div>
        )}
      </div>

      <div className="card">
        <h3>Jury, approvals and execution</h3>
        {!intent && can("intents.propose") && <button className="primary" onClick={propose} disabled={busy}>Run jury and create intent</button>}
        {!intent && !can("intents.propose") && <p className="muted">Your role cannot propose actions.</p>}
        {prop && (
          <div className="tiers">
            {Object.entries(prop.tiers).map(([k, v]: any) => <div key={k} className={`tier ${v.verdict}`}><strong>{k}</strong><br />{v.verdict}<br /><code>{v.hash.slice(0, 8)}</code></div>)}
          </div>
        )}
        {prop && <p className="muted small">Final: <span className={`pill ${prop.final.verdict === "approve" ? "ok" : "bad"}`}>{prop.final.verdict}</span>{prop.auto_approved && " · auto-approved by earned autonomy"}</p>}
        {intent && (
          <>
            <p>Intent <code>{intent.id}</code> · {intent.action} {money(intent.amount_minor, intent.currency)} · Class {intent.risk_class} · <span className="pill">{intent.status}</span></p>
            {intent.approvals.map((x: any, i: number) => <p key={i} className="small muted">{x.decision} by {x.role} at {x.created_at.slice(0, 19)}</p>)}
            {intent.status === "pending_approval" && can("intents.decide") && <><button className="primary" onClick={() => decide("approve")} disabled={busy}>Approve</button><button onClick={() => decide("deny")} disabled={busy}>Deny</button></>}
            {intent.status === "approved" && can("actor.run") && <button className="primary" onClick={runActor} disabled={busy}>Run actor now (demo)</button>}
            {intent.execution && <p className="small">Executed in <strong>{intent.execution.mode}</strong> mode · ref <code>{intent.execution.payment_ref}</code></p>}
            {intent.status === "executed" && <p><Link to="/receipts">Open the v2 receipt</Link></p>}
            {intent.risk_class === "C" && <p className="muted small">Class C needs two distinct humans: a lead and an admin.</p>}
          </>
        )}
        {err && <p className="error">{err}</p>}
      </div>
    </>
  );
}
