import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  Brain,
  Download,
  Eye,
  EyeOff,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import {
  createMemory,
  deleteMemory,
  downloadMemoriesExport,
  listMemories,
  updateMemory,
} from "../lib/api.js";

const KIND_FILTERS = [
  { key: "", label: "All" },
  { key: "preference", label: "Preferences" },
  { key: "decision", label: "Decisions" },
  { key: "fact", label: "Facts" },
];

export default function MemoriesPage({ user, onBack }) {
  const [memories, setMemories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [kindFilter, setKindFilter] = useState("");
  const [showDisabled, setShowDisabled] = useState(true);

  const [newKind, setNewKind] = useState("preference");
  const [newContent, setNewContent] = useState("");
  const [newImportance, setNewImportance] = useState(0.85);
  const [submitting, setSubmitting] = useState(false);

  const [editingId, setEditingId] = useState(null);
  const [editDraft, setEditDraft] = useState("");
  const [editKind, setEditKind] = useState("preference");

  const isAdmin = user?.role === "admin";

  const loadMemories = useCallback(async () => {
    if (isAdmin) {
      setMemories([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await listMemories(null, {
        kind: kindFilter || undefined,
        includeDisabled: showDisabled,
      });
      setMemories(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [isAdmin, kindFilter, showDisabled]);

  useEffect(() => {
    loadMemories();
  }, [loadMemories]);

  async function handleCreate(e) {
    e.preventDefault();
    if (!newContent.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createMemory(null, {
        kind: newKind,
        content: newContent.trim(),
        importance: Number(newImportance),
      });
      setMemories((prev) => [created, ...prev]);
      setNewContent("");
    } catch (e) {
      setError(e.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleToggleActive(mem) {
    setError(null);
    try {
      const updated = await updateMemory(null, mem.id, { is_active: !mem.is_active });
      setMemories((prev) => prev.map((m) => (m.id === mem.id ? updated : m)));
    } catch (e) {
      setError(e.message);
    }
  }

  function startEdit(mem) {
    setEditingId(mem.id);
    setEditDraft(mem.content);
    setEditKind(mem.kind);
  }

  async function commitEdit(memId) {
    if (editDraft.trim().length < 6) return;
    setError(null);
    try {
      const updated = await updateMemory(null, memId, {
        kind: editKind,
        content: editDraft.trim(),
      });
      setMemories((prev) => prev.map((m) => (m.id === memId ? updated : m)));
      setEditingId(null);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleDelete(memId) {
    setError(null);
    try {
      await deleteMemory(null, memId);
      setMemories((prev) => prev.filter((m) => m.id !== memId));
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleExport() {
    setError(null);
    try {
      await downloadMemoriesExport(null);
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
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <button
            type="button"
            className="btn btn-secondary"
            style={{ padding: "7px 12px", fontSize: "0.86rem" }}
            onClick={onBack}
          >
            <ArrowLeft size={15} /> Back
          </button>
          <div>
            <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
              <Brain size={20} /> Research Memories
            </h2>
            <p style={{ margin: "2px 0 0", fontSize: "0.84rem", color: "var(--muted)" }}>
              Durable preferences, decisions, and project context automatically extracted from your chats or added manually.
            </p>
          </div>
        </div>
        {!isAdmin && (
          <button type="button" className="btn btn-secondary" onClick={handleExport}>
            <Download size={15} /> Export JSON
          </button>
        )}
      </div>

      {isAdmin ? (
        <div className="card">
          <p style={{ margin: 0, color: "var(--muted)" }}>
            Admin accounts are excluded from storing or viewing private research memories to preserve user privacy.
          </p>
        </div>
      ) : (
        <>
          {error && (
            <div className="card" style={{ borderColor: "var(--danger)", color: "var(--danger)" }}>
              {error}
            </div>
          )}

          <form className="card" onSubmit={handleCreate}>
            <h3 style={{ marginTop: 0, fontSize: "1rem" }}>Add a memory</h3>
            <div style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                <select
                  className="input"
                  style={{ width: 160 }}
                  aria-label="Memory kind"
                  value={newKind}
                  onChange={(e) => setNewKind(e.target.value)}
                >
                  <option value="preference">Preference</option>
                  <option value="decision">Decision</option>
                  <option value="fact">Fact</option>
                </select>
                <input
                  className="input"
                  style={{ flex: "1 1 280px" }}
                  placeholder="e.g., Prefer comparison tables and peer-reviewed papers after 2022"
                  value={newContent}
                  onChange={(e) => setNewContent(e.target.value)}
                  disabled={submitting}
                />
                <label
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: "0.82rem",
                    color: "var(--muted)",
                  }}
                >
                  Importance: {Math.round(newImportance * 100)}%
                  <input
                    type="range"
                    min="0.5"
                    max="1"
                    step="0.05"
                    value={newImportance}
                    onChange={(e) => setNewImportance(e.target.value)}
                  />
                </label>
                <button
                  type="submit"
                  className="btn"
                  disabled={submitting || newContent.trim().length < 6}
                >
                  <Plus size={15} /> Add
                </button>
              </div>
            </div>
          </form>

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 10,
              flexWrap: "wrap",
              marginBottom: 14,
            }}
          >
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {KIND_FILTERS.map((f) => (
                <button
                  key={f.key || "all"}
                  type="button"
                  className={`filter-pill ${kindFilter === f.key ? "active" : ""}`}
                  onClick={() => setKindFilter(f.key)}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.84rem", color: "var(--muted)" }}>
              <input
                type="checkbox"
                checked={showDisabled}
                onChange={(e) => setShowDisabled(e.target.checked)}
              />
              Show disabled
            </label>
          </div>

          {loading ? (
            <div className="card" style={{ color: "var(--muted)" }}>Loading memories...</div>
          ) : memories.length === 0 ? (
            <div className="card" style={{ color: "var(--muted)" }}>
              No memories yet. Important preferences and research decisions from your follow-up chats will appear here automatically.
            </div>
          ) : (
            <div style={{ display: "grid", gap: 12 }}>
              {memories.map((m) => {
                const isEditing = editingId === m.id;
                const isAuto = m.metadata?.source === "auto_extracted";
                return (
                  <div
                    key={m.id}
                    className="card"
                    style={{
                      marginBottom: 0,
                      opacity: m.is_active ? 1 : 0.6,
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "flex-start",
                        gap: 10,
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                        <span className="badge">{m.kind}</span>
                        <span className={`badge ${isAuto ? "badge-warn" : "badge-ok"}`}>
                          {isAuto ? "auto-extracted" : "manual"}
                        </span>
                        <span className="badge">{Math.round((m.importance ?? 0.8) * 100)}%</span>
                        <span className="badge">{m.run_id ? "Run-scoped" : "Global"}</span>
                        {!m.is_active && <span className="badge badge-err">disabled</span>}
                      </div>

                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className="icon-btn"
                          title={m.is_active ? "Disable memory" : "Enable memory"}
                          aria-label={m.is_active ? "Disable memory" : "Enable memory"}
                          onClick={() => handleToggleActive(m)}
                        >
                          {m.is_active ? <EyeOff size={14} /> : <Eye size={14} />}
                        </button>
                        <button
                          type="button"
                          className="icon-btn"
                          title="Edit memory"
                          aria-label="Edit memory"
                          onClick={() => startEdit(m)}
                        >
                          <Pencil size={14} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn danger"
                          title="Delete memory"
                          aria-label="Delete memory"
                          onClick={() => handleDelete(m.id)}
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>

                    {isEditing ? (
                      <div style={{ marginTop: 10, display: "grid", gap: 8 }}>
                        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                          <select
                            className="input"
                            style={{ width: 150 }}
                            value={editKind}
                            onChange={(e) => setEditKind(e.target.value)}
                          >
                            <option value="preference">Preference</option>
                            <option value="decision">Decision</option>
                            <option value="fact">Fact</option>
                          </select>
                          <input
                            className="input"
                            style={{ flex: "1 1 260px" }}
                            value={editDraft}
                            onChange={(e) => setEditDraft(e.target.value)}
                          />
                        </div>
                        <div style={{ display: "flex", gap: 8 }}>
                          <button
                            type="button"
                            className="btn"
                            style={{ padding: "6px 12px", fontSize: "0.82rem" }}
                            onClick={() => commitEdit(m.id)}
                          >
                            Save
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            style={{ padding: "6px 12px", fontSize: "0.82rem" }}
                            onClick={() => setEditingId(null)}
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : (
                      <p style={{ margin: "10px 0 0", lineHeight: 1.5 }}>{m.content}</p>
                    )}

                    {m.metadata?.rationale && (
                      <p style={{ margin: "6px 0 0", fontSize: "0.78rem", color: "var(--muted)" }}>
                        Why saved: {m.metadata.rationale}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </main>
  );
}
