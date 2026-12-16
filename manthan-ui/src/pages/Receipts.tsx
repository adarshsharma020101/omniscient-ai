import { useEffect, useState } from "react";
import { api } from "../api";

type Check = { check: string; ok: boolean; detail: string };
type Verdict = { valid: boolean; checks: Check[] };

function Checks({ v, title }: { v: Verdict; title: string }) {
  return (
    <div className="card">
      <div className="row"><strong>{title}</strong><span className={"pill " + (v.valid ? "ok" : "bad")}>{v.valid ? "VALID" : "INVALID"}</span></div>
      <ul className="checks">{v.checks.map((c) => <li key={c.check} className={c.ok ? "ok" : "bad"}>{c.ok ? "✓" : "✗"} {c.check} <span className="muted">{c.detail}</span></li>)}</ul>
    </div>
  );
}

export default function Receipts() {
  const [list, setList] = useState<{ id: string; case_id: string; receipt_hash: string; created_at: string }[] | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [tampered, setTampered] = useState<Verdict | null>(null);
  const [raw, setRaw] = useState("");
  useEffect(() => { api("/receipts").then(setList); }, []);

  const verify = async (id: string) => { setTampered(null); setVerdict(await api<Verdict>(`/receipts/${id}/verify`, { method: "POST" })); };
  const tamper = async (id: string) => { const r = await api(`/receipts/${id}/tamper-simulation`, { method: "POST" }); setVerdict(r.original); setTampered(r.tampered); };
  const show = async (id: string) => setRaw(JSON.stringify(await api(`/receipts/${id}`), null, 2));

  return (
    <>
      <h2>Receipt Vault</h2>
      <p className="muted">Every decision ships with a self-contained receipt. It verifies offline with <code>omni receipt verify receipt.json</code>.</p>
      {!list && <p className="muted">Loading…</p>}
      {list?.length === 0 && <p className="muted">No receipts yet.</p>}
      {list?.map((r) => (
        <div className="card" key={r.id}>
          <div className="row"><strong>{r.case_id}</strong><code>{r.receipt_hash.slice(0, 16)}…</code></div>
          <button onClick={() => verify(r.id)}>Verify</button>
          <button onClick={() => tamper(r.id)}>Simulate tampering</button>
          <button onClick={() => show(r.id)}>View JSON</button>
        </div>
      ))}
      {verdict && <Checks v={verdict} title="Verification of stored receipt" />}
      {tampered && <Checks v={tampered} title="Same receipt after changing the capture amount ×10 (in a copy)" />}
      {raw && <pre className="json">{raw}</pre>}
    </>
  );
}
