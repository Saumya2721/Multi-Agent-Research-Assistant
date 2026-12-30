import { useCallback, useEffect, useState } from "react";
import { Bell, CheckCheck, ExternalLink } from "lucide-react";
import {
  listUpdates,
  markAllUpdatesRead,
  markUpdateRead,
} from "../lib/api.js";

export default function UpdatesPage({ onOpenRun, onUnreadCountChange }) {
  const [updates, setUpdates] = useState([]);
  const [loading, setLoading] = useState(true);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listUpdates(null, { unreadOnly });
      setUpdates(data);
      if (onUnreadCountChange && !unreadOnly) {
        onUnreadCountChange(data.filter((u) => !u.read_at && u.should_notify).length);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [unreadOnly, onUnreadCountChange]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleMarkRead(id) {
    setError(null);
    try {
      const upd = await markUpdateRead(null, id);
      setUpdates((prev) => {
        const next = prev.map((u) => (u.id === id ? upd : u));
        if (onUnreadCountChange) {
          onUnreadCountChange(next.filter((u) => !u.read_at && u.should_notify).length);
        }
        return next;
      });
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleMarkAllRead() {
    setError(null);
    try {
      await markAllUpdatesRead(null);
      setUpdates((prev) => prev.map((u) => ({ ...u, read_at: u.read_at || new Date().toISOString() })));
      if (onUnreadCountChange) onUnreadCountChange(0);
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <main className="main">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
          marginBottom: 18,
        }}
      >
        <div>
          <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
            <Bell size={20} /> Updates Feed
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: "0.86rem", color: "var(--muted)" }}>
            Material changes detected by your scheduled research objectives (no-change runs never notify).
          </p>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.84rem", color: "var(--muted)" }}>
            <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
            Unread only
          </label>
          <button type="button" className="btn btn-secondary" onClick={handleMarkAllRead}>
            <CheckCheck size={15} /> Mark All Read
          </button>
        </div>
      </div>

      {error && (
        <div className="card" style={{ borderColor: "var(--danger)", color: "var(--danger)" }}>
          {error}
        </div>
      )}

      {loading ? (
        <div className="card" style={{ color: "var(--muted)" }}>Loading updates...</div>
      ) : updates.length === 0 ? (
        <div className="card" style={{ color: "var(--muted)" }}>
          You&apos;re all caught up. Updates from scheduled research objectives will appear here when new papers or contradictions are found.
        </div>
      ) : (
        <div style={{ display: "grid", gap: 12 }}>
          {updates.map((u) => {
            const isUnread = !u.read_at && u.should_notify;
            return (
              <div
                key={u.id}
                className="card"
                style={{
                  marginBottom: 0,
                  borderColor: isUnread ? "var(--accent)" : "var(--border)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    {isUnread && <span className="badge badge-ok">New</span>}
                    <span className={`badge ${u.material_change ? "badge-warn" : ""}`}>
                      {u.material_change ? "Material change" : "No change"}
                    </span>
                    <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                      {new Date(u.created_at).toLocaleString()}
                    </span>
                  </div>
                  <div style={{ display: "flex", gap: 6 }}>
                    {u.run_id && onOpenRun && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        style={{ padding: "5px 10px", fontSize: "0.8rem" }}
                        onClick={() => onOpenRun(u.run_id)}
                      >
                        <ExternalLink size={13} /> View Run
                      </button>
                    )}
                    {!u.read_at && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        style={{ padding: "5px 10px", fontSize: "0.8rem" }}
                        onClick={() => handleMarkRead(u.id)}
                      >
                        Mark Read
                      </button>
                    )}
                  </div>
                </div>

                <p style={{ margin: "10px 0 6px" }}>{u.summary}</p>
                {u.new_papers?.length > 0 && (
                  <p style={{ margin: "4px 0", fontSize: "0.82rem", color: "var(--muted)" }}>
                    New papers: {u.new_papers.map((p) => p.title).join("; ")}
                  </p>
                )}
                {u.disagreements?.length > 0 && (
                  <p style={{ margin: "4px 0", fontSize: "0.82rem", color: "var(--warn)" }}>
                    Disagreements: {u.disagreements.join(" | ")}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </main>
  );
}
