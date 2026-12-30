import { useCallback, useEffect, useState } from "react";
import { History, Library, Search, Trash2 } from "lucide-react";
import StatusBadge from "../components/StatusBadge.jsx";
import {
  getFindingVersions,
  listFindings,
  revokeFinding,
  searchFindings,
} from "../lib/api.js";

const STATUS_FILTERS = [
  { key: "", label: "Active" },
  { key: "updated", label: "Updated" },
  { key: "challenged", label: "Challenged" },
  { key: "superseded", label: "Superseded" },
];

export default function FindingsPage() {
  const [findings, setFindings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [query, setQuery] = useState("");
  const [versionsMap, setVersionsMap] = useState({});

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = query.trim()
        ? await searchFindings(null, query.trim())
        : await listFindings(null, { status: statusFilter || undefined });
      setFindings(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [query, statusFilter]);

  useEffect(() => {
    load();
  }, [load]);

  async function toggleVersions(findingId) {
    if (versionsMap[findingId]) {
      setVersionsMap((prev) => {
        const next = { ...prev };
        delete next[findingId];
        return next;
      });
      return;
    }
    try {
      const vers = await getFindingVersions(null, findingId);
      setVersionsMap((prev) => ({ ...prev, [findingId]: vers }));
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleRevoke(findingId) {
    setError(null);
    try {
      await revokeFinding(null, findingId);
      setFindings((prev) => prev.filter((f) => f.id !== findingId));
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <main className="main">
      <div style={{ marginBottom: 18 }}>
        <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
          <Library size={20} /> Findings Library
        </h2>
        <p style={{ margin: "4px 0 0", fontSize: "0.86rem", color: "var(--muted)" }}>
          Reusable, provenance-linked findings accumulated across your research runs with full version history.
        </p>
      </div>

      {error && (
        <div className="card" style={{ borderColor: "var(--danger)", color: "var(--danger)" }}>
          {error}
        </div>
      )}

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 14 }}>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            load();
          }}
          style={{ display: "flex", gap: 8, flex: "1 1 260px" }}
        >
          <input
            className="input"
            placeholder="Search findings across runs..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn btn-secondary">
            <Search size={15} />
          </button>
        </form>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {STATUS_FILTERS.map((f) => (
            <button
              key={f.key || "active"}
              type="button"
              className={`filter-pill ${statusFilter === f.key && !query.trim() ? "active" : ""}`}
              onClick={() => {
                setQuery("");
                setStatusFilter(f.key);
              }}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className="card" style={{ color: "var(--muted)" }}>Loading findings...</div>
      ) : findings.length === 0 ? (
        <div className="card" style={{ color: "var(--muted)" }}>
          No findings recorded yet. Complete a research run to populate your reusable findings library.
        </div>
      ) : (
        <div style={{ display: "grid", gap: 12 }}>
          {findings.map((f) => (
            <div key={f.id} className="card" style={{ marginBottom: 0 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  <StatusBadge status={f.verification_status} />
                  <span className="badge">{f.status}</span>
                  <span className="badge">{f.scope}</span>
                  <span className="badge">v{f.current_version}</span>
                  <span className="badge">{Math.round((f.confidence ?? 0.5) * 100)}%</span>
                </div>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className="icon-btn"
                    title="View version history"
                    aria-label="View version history"
                    onClick={() => toggleVersions(f.id)}
                  >
                    <History size={14} />
                  </button>
                  <button
                    type="button"
                    className="icon-btn danger"
                    title="Revoke finding"
                    aria-label="Revoke finding"
                    onClick={() => handleRevoke(f.id)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>

              <p style={{ margin: "10px 0 6px", lineHeight: 1.55 }}>{f.statement}</p>
              {f.provenance?.paper_title && (
                <p style={{ margin: 0, fontSize: "0.8rem", color: "var(--muted)" }}>
                  Source: {f.provenance.paper_title}
                  {f.provenance.doi ? ` · DOI: ${f.provenance.doi}` : ""}
                </p>
              )}

              {versionsMap[f.id] && (
                <div
                  style={{
                    marginTop: 10,
                    paddingTop: 10,
                    borderTop: "1px solid var(--border)",
                    fontSize: "0.82rem",
                    color: "var(--muted)",
                  }}
                >
                  <strong style={{ color: "var(--text)" }}>Version History</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                    {versionsMap[f.id].map((v) => (
                      <li key={v.id}>
                        v{v.version} — <strong>{v.status}</strong> ({v.verification_status}, {Math.round(v.confidence * 100)}%)
                        {v.change_reason ? ` · ${v.change_reason}` : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </main>
  );
}
