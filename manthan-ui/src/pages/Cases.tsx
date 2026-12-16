import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, money } from "../api";

type Case = { id: string; title: string; case_type: string; status: string; amount_minor: number; currency: string; deadline_at: string; valid_at: string; known_at: string };

export default function Cases() {
  const [rows, setRows] = useState<Case[] | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api<Case[]>("/cases").then(setRows).catch((e) => setErr(e.message)); }, []);
  return (
    <>
      <h2>Cases</h2>
      {err && <p className="error">{err}</p>}
      {!rows && !err && <p className="muted">Loading…</p>}
      {rows?.length === 0 && <p className="muted">No cases yet.</p>}
      {rows?.map((c) => (
        <div className="card" key={c.id}>
          <div className="row"><strong><Link to={`/cases/${c.id}`}>{c.title}</Link></strong><span className="pill">{c.status}</span></div>
          <p className="muted">{c.case_type.replace(/_/g, " ")} · disputed {money(c.amount_minor, c.currency)} · deadline {c.deadline_at.slice(0, 10)}</p>
          <p className="muted">Evidence as of valid {c.valid_at.slice(0, 10)} / known {c.known_at.slice(0, 10)}</p>
        </div>
      ))}
      <p className="muted small">Open a case for the Courtroom: cited brief, what I do not know, swarm, jury, approvals and receipts.</p>
    </>
  );
}
