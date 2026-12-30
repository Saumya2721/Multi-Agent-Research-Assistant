import { useCallback, useEffect, useState } from "react";
import { Archive, ExternalLink, Pause, Play, Plus, Radar, Zap } from "lucide-react";
import StatusBadge from "../components/StatusBadge.jsx";
import {
  archiveObjective,
  createObjective,
  listObjectives,
  pauseObjective,
  resumeObjective,
  runObjectiveNow,
} from "../lib/api.js";

export default function ObjectivesPage({ onOpenRun, maxPapersLimit = 4, isAdmin = false }) {
  const [objectives, setObjectives] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [title, setTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [cadence, setCadence] = useState("weekly");
  const [maxPapers, setMaxPapers] = useState(maxPapersLimit);
  const [onNewPaper, setOnNewPaper] = useState(true);
  const [onContradiction, setOnContradiction] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setMaxPapers(maxPapersLimit);
  }, [maxPapersLimit]);

  const load = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      setObjectives(await listObjectives(null));
    } catch (e) {
      if (!silent) setError(e.message);
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
  }, [load]);

  // Auto-poll every 3s while any objective's latest run is queued or running
  useEffect(() => {
    const hasActiveRun = objectives.some(
      (o) => o.last_run_status === "queued" || o.last_run_status === "running"
    );
    if (!hasActiveRun) return;
    const timer = window.setInterval(() => {
      load(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [objectives, load]);

  async function handleCreate(e) {
    e.preventDefault();
    if (title.trim().length < 2 || question.trim().length < 4) return;
    setSubmitting(true);
    setError(null);
    try {
      const payload = {
        title: title.trim(),
        question: question.trim(),
        cadence,
        notification_policy: {
          on_new_paper: onNewPaper,
          on_contradiction: onContradiction,
          min_relevance: 0.5,
        },
      };
      if (isAdmin) {
        payload.max_papers = Number(maxPapers);
      }
      const created = await createObjective(null, payload);
      setObjectives((prev) => [created, ...prev]);
      setTitle("");
      setQuestion("");
    } catch (e) {
      setError(e.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handlePause(id) {
    setError(null);
    try {
      const upd = await pauseObjective(null, id);
      setObjectives((prev) => prev.map((o) => (o.id === id ? upd : o)));
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleResume(id) {
    setError(null);
    try {
      const upd = await resumeObjective(null, id);
      setObjectives((prev) => prev.map((o) => (o.id === id ? upd : o)));
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleArchive(id) {
    setError(null);
    try {
      const upd = await archiveObjective(null, id);
      setObjectives((prev) => prev.map((o) => (o.id === id ? upd : o)));
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleRunNow(id) {
    setError(null);
    try {
      const run = await runObjectiveNow(null, id);
      if (onOpenRun && run?.id) {
        onOpenRun(run.id);
      }
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <main className="main">
      <div style={{ marginBottom: 18 }}>
        <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
          <Radar size={20} /> Research Objectives
        </h2>
        <p style={{ margin: "4px 0 0", fontSize: "0.86rem", color: "var(--muted)" }}>
          Track ongoing research questions on a schedule. Alerts trigger only when new papers or contradictions appear.
        </p>
      </div>

      {error && (
        <div className="card" style={{ borderColor: "var(--danger)", color: "var(--danger)" }}>
          {error}
        </div>
      )}

      <form className="card" onSubmit={handleCreate}>
        <h3 style={{ marginTop: 0, fontSize: "1rem" }}>Create an objective</h3>
        <div style={{ display: "grid", gap: 10 }}>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ flex: "1 1 200px" }}
              placeholder="Title (e.g., Biomedical RAG Tracking)"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              disabled={submitting}
            />
            <select
              className="input"
              style={{ width: 150 }}
              aria-label="Cadence"
              value={cadence}
              onChange={(e) => setCadence(e.target.value)}
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="biweekly">Biweekly</option>
              <option value="monthly">Monthly</option>
              <option value="manual">Manual only</option>
            </select>
            {isAdmin ? (
              <input
                className="input"
                style={{ width: 110 }}
                type="number"
                min={1}
                max={15}
                aria-label="Max papers"
                value={maxPapers}
                onChange={(e) => setMaxPapers(e.target.value)}
              />
            ) : (
              <span className="badge" style={{ alignSelf: "center", padding: "8px 12px" }}>
                {maxPapersLimit} papers max
              </span>
            )}
          </div>
          <input
            className="input"
            placeholder="Research question to monitor..."
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={submitting}
          />
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
            <div style={{ display: "flex", gap: 14, fontSize: "0.84rem", color: "var(--muted)" }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <input type="checkbox" checked={onNewPaper} onChange={(e) => setOnNewPaper(e.target.checked)} />
                Notify on new papers
              </label>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <input type="checkbox" checked={onContradiction} onChange={(e) => setOnContradiction(e.target.checked)} />
                Notify on contradictions
              </label>
            </div>
            <button type="submit" className="btn" disabled={submitting || title.trim().length < 2 || question.trim().length < 4}>
              <Plus size={15} /> Create Objective
            </button>
          </div>
        </div>
      </form>

      {loading ? (
        <div className="card" style={{ color: "var(--muted)" }}>Loading objectives...</div>
      ) : objectives.length === 0 ? (
        <div className="card" style={{ color: "var(--muted)" }}>
          No objectives yet. Create one above to monitor a topic automatically over time.
        </div>
      ) : (
        <div style={{ display: "grid", gap: 12 }}>
          {objectives.map((o) => (
            <div key={o.id} className="card" style={{ marginBottom: 0 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
                <div>
                  <h3 style={{ margin: 0 }}>{o.title}</h3>
                  <p style={{ margin: "4px 0 8px", fontSize: "0.9rem", color: "var(--muted)" }}>{o.question}</p>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    <StatusBadge status={o.status} />
                    <span className="badge">{o.cadence}</span>
                    <span className="badge">v{o.version}</span>
                    <span className="badge">health: {o.health}</span>
                    {o.last_run_status && (
                      <>
                        <StatusBadge status={o.last_run_status} />
                        {o.last_run_stage && (
                          <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                            Stage: {o.last_run_stage}
                          </span>
                        )}
                      </>
                    )}
                    {o.next_run_at && (
                      <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                        Next: {new Date(o.next_run_at).toLocaleDateString()}
                      </span>
                    )}
                    {o.last_error && (
                      <span style={{ fontSize: "0.78rem", color: "var(--danger)" }}>{o.last_error}</span>
                    )}
                  </div>
                </div>

                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {o.last_run_id && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      style={{ padding: "6px 10px", fontSize: "0.82rem" }}
                      onClick={() => onOpenRun && onOpenRun(o.last_run_id)}
                    >
                      <ExternalLink size={14} />{" "}
                      {o.last_run_status === "queued" || o.last_run_status === "running"
                        ? "Check Status"
                        : "View Latest Run"}
                    </button>
                  )}
                  {o.status !== "archived" && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      style={{ padding: "6px 10px", fontSize: "0.82rem" }}
                      onClick={() => handleRunNow(o.id)}
                    >
                      <Zap size={14} /> Run Now
                    </button>
                  )}
                  {o.status === "active" && (
                    <button
                      type="button"
                      className="icon-btn"
                      title="Pause objective"
                      aria-label={`Pause ${o.title}`}
                      onClick={() => handlePause(o.id)}
                    >
                      <Pause size={15} />
                    </button>
                  )}
                  {o.status === "paused" && (
                    <button
                      type="button"
                      className="icon-btn"
                      title="Resume objective"
                      aria-label={`Resume ${o.title}`}
                      onClick={() => handleResume(o.id)}
                    >
                      <Play size={15} />
                    </button>
                  )}
                  {o.status !== "archived" && (
                    <button
                      type="button"
                      className="icon-btn danger"
                      title="Archive objective"
                      aria-label={`Archive ${o.title}`}
                      onClick={() => handleArchive(o.id)}
                    >
                      <Archive size={15} />
                    </button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </main>
  );
}
