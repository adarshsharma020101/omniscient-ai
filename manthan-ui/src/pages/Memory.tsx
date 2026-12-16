import { useEffect, useState } from "react";
import { api } from "../api";

type Result = { columns: string[]; rows: unknown[][]; valid_at: string; known_at: string };
type Q = { id: string; source_key: string; trust_tier: number; matched: string; text: string | null; payload: Record<string, unknown> };
const BASE = Date.UTC(2026, 10, 1);
const dayIso = (n: number) => new Date(BASE + n * 86400000).toISOString();
const PRESETS = [
  ["Refund policy in force", "SELECT version_hash, auto_approve_cap_minor, body FROM world_v_policy"],
  ["Payment", "SELECT entity_id, amount_minor, currency, status, refunded_minor FROM world_v_payment"],
  ["Dispute", "SELECT entity_id, reason, status, deadline_at FROM world_v_dispute"],
];

export default function Memory() {
  const [sql, setSql] = useState(PRESETS[0][1]);
  const [validDay, setValidDay] = useState(5);
  const [knownDay, setKnownDay] = useState(5);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState("");
  const [quar, setQuar] = useState<Q[]>([]);
  const [term, setTerm] = useState("deliverables");
  const [hits, setHits] = useState<{ lexical: { text: string; snapshot_sha: string; trust_tier: number }[] } | null>(null);

  const run = async () => {
    setErr("");
    try { setRes(await api<Result>("/memory/sql", { method: "POST", body: { sql, valid_at: dayIso(validDay), known_at: dayIso(knownDay) } })); }
    catch (e) { setRes(null); setErr((e as Error).message); }
  };
  useEffect(() => { run(); /* eslint-disable-next-line */ }, [validDay, knownDay]);
  useEffect(() => { api<Q[]>("/memory/quarantine").then(setQuar).catch(() => setQuar([])); }, []);

  return (
    <>
      <h2>Memory &amp; Time Machine</h2>
      <p className="muted">Two independent clocks: <b>valid time</b> is when something was true in the business; <b>knowledge time</b> is when we learned it. Demo timeline: Day 0 = 2026-11-01. The refund policy changed on Day 3 but was only ingested on Day 8.</p>
      <div className="card sliders">
        <label>Valid time: Day {validDay}<input type="range" min={-5} max={20} value={validDay} onChange={(e) => setValidDay(+e.target.value)} /></label>
        <label>Knowledge time: Day {knownDay}<input type="range" min={-5} max={20} value={knownDay} onChange={(e) => setKnownDay(+e.target.value)} /></label>
      </div>
      <div className="card">
        <div className="presets">{PRESETS.map(([l, s]) => <button key={l} onClick={() => setSql(s)}>{l}</button>)}</div>
        <textarea value={sql} onChange={(e) => setSql(e.target.value)} rows={3} spellCheck={false} aria-label="memory_sql query" />
        <button className="primary" onClick={run}>Run memory_sql</button>
        <p className="muted small">Read-only. Only world_v_* views and exp_episode; org, quarantine and time cutoffs are enforced server-side.</p>
        {err && <p className="error" role="alert">{err}</p>}
        {res && (res.rows.length === 0 ? <p className="muted">No rows visible at this (valid, known) point.</p> : (
          <div className="scroll"><table><thead><tr>{res.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>{res.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{String(v)}</td>)}</tr>)}</tbody></table></div>
        ))}
      </div>
      <div className="card">
        <h3>Text search (FTS5)</h3>
        <input value={term} onChange={(e) => setTerm(e.target.value)} onKeyDown={(e) => e.key === "Enter" && api("/memory/search?q=" + encodeURIComponent(term)).then(setHits)} aria-label="search" />
        <button onClick={() => api("/memory/search?q=" + encodeURIComponent(term)).then(setHits)}>Search</button>
        {hits?.lexical.map((h) => <blockquote key={h.snapshot_sha}>{h.text}<footer>tier {h.trust_tier} · snapshot {h.snapshot_sha.slice(0, 12)}…</footer></blockquote>)}
      </div>
      <div className="card">
        <h3>Quarantine <small>({quar.length})</small></h3>
        <p className="muted small">Instruction-like content from untrusted sources. Shown as quoted data only, never indexed or used by tools.</p>
        {quar.map((q) => (
          <blockquote className="danger" key={q.id}>“{q.text ?? JSON.stringify(q.payload)}”<footer>{q.source_key} · tier {q.trust_tier}</footer></blockquote>
        ))}
      </div>
    </>
  );
}
