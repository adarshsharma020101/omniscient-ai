import { useEffect, useState, type ReactNode } from "react";
import { Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";
import { api, ApiError, type Me } from "./api";
import { AuthCtx, useAuth } from "./authContext";
import Login from "./pages/Login";
import Cases from "./pages/Cases";
import Memory from "./pages/Memory";
import Receipts from "./pages/Receipts";
import Settings from "./pages/Settings";
import CaseDetail from "./pages/CaseDetail";
import Mirror from "./pages/Mirror";
import Evolution from "./pages/Evolution";

function Shell({ children }: { children: ReactNode }) {
  const { me, setMe } = useAuth();
  const nav = useNavigate();
  const logout = async () => {
    try { await api("/auth/logout", { method: "POST" }); } catch { /* already gone */ }
    setMe(null);
    nav("/login");
  };
  return (
    <div className="shell">
      <aside>
        <h1>OmniScient<span> AI</span></h1>
        <nav aria-label="Main">
          <NavLink to="/cases">Cases</NavLink>
          <NavLink to="/mirror">Mirror</NavLink>
          <NavLink to="/evolution">Evolution &amp; Tools</NavLink>
          <NavLink to="/memory">Memory &amp; Time</NavLink>
          <NavLink to="/receipts">Receipt Vault</NavLink>
          <NavLink to="/settings">Settings</NavLink>
        </nav>
        <div className="who">
          <strong>{me?.name}</strong>
          <span>{me?.role} · {me?.org_name}</span>
          <button onClick={logout}>Sign out</button>
        </div>
      </aside>
      <main>{children}</main>
    </div>
  );
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    api<Me>("/auth/me").then(setMe).catch((e) => { if (!(e instanceof ApiError)) console.error(e); }).finally(() => setReady(true));
  }, []);

  if (!ready) return <div className="center muted">Loading…</div>;
  const guard = (el: ReactNode) => (me ? <Shell>{el}</Shell> : <Navigate to="/login" replace />);
  return (
    <AuthCtx.Provider value={{ me, setMe }}>
      <Routes>
        <Route path="/login" element={me ? <Navigate to="/cases" replace /> : <Login />} />
        <Route path="/cases" element={guard(<Cases />)} />
        <Route path="/cases/:id" element={guard(<CaseDetail />)} />
        <Route path="/mirror" element={guard(<Mirror />)} />
        <Route path="/evolution" element={guard(<Evolution />)} />
        <Route path="/memory" element={guard(<Memory />)} />
        <Route path="/receipts" element={guard(<Receipts />)} />
        <Route path="/settings" element={guard(<Settings />)} />
        <Route path="*" element={<Navigate to={me ? "/cases" : "/login"} replace />} />
      </Routes>
    </AuthCtx.Provider>
  );
}
