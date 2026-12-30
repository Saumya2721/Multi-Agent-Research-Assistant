import { useCallback, useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Check,
  Clapperboard,
  Code2,
  Copy,
  Download,
  Film,
  Loader2,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  createExplainer,
  deleteExplainer,
  downloadExplainerScript,
  getExplainerVideoUrl,
  listExplainers,
  renderExplainer,
  updateExplainer,
} from "../lib/api.js";

const LEVELS = ["beginner", "intermediate", "advanced"];

export default function ExplainerPanel({
  runId,
  papers = [],
  defaultLevel = "intermediate",
  manimRenderEnabled = false,
}) {
  const [explainers, setExplainers] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [rendering, setRendering] = useState(false);
  const [copiedCode, setCopiedCode] = useState(false);
  const [error, setError] = useState(null);

  const [paperScope, setPaperScope] = useState("");
  const [level, setLevel] = useState(defaultLevel);
  const [useLatex, setUseLatex] = useState(false);

  const [draftScenes, setDraftScenes] = useState([]);
  const [draftCode, setDraftCode] = useState("");

  const active = explainers.find((e) => e.id === activeId) || null;

  const hydrateDraft = useCallback((item) => {
    setDraftScenes(item?.storyboard?.scenes || []);
    setDraftCode(item?.manim_code || "");
  }, []);

  const refresh = useCallback(async () => {
    if (!runId) return;
    setLoading(true);
    try {
      const rows = await listExplainers(null, runId);
      setExplainers(rows || []);
      if (rows?.length) {
        setActiveId((prev) => {
          const keep = rows.find((r) => r.id === prev);
          const chosen = keep || rows[0];
          hydrateDraft(chosen);
          return chosen.id;
        });
      } else {
        setActiveId(null);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [runId, hydrateDraft]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Poll while server-side Manim MCP render is active
  useEffect(() => {
    if (!active || (active.render_status !== "queued" && active.render_status !== "rendering")) return;
    const timer = window.setInterval(async () => {
      try {
        const rows = await listExplainers(null, runId);
        setExplainers(rows || []);
      } catch {
        // retry on next tick
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [active, runId]);

  async function handleGenerate() {
    setError(null);
    setGenerating(true);
    try {
      const created = await createExplainer(null, runId, {
        paper_id: paperScope || null,
        expertise_level: level,
        use_latex: useLatex,
      });
      setExplainers((prev) => [created, ...prev]);
      setActiveId(created.id);
      hydrateDraft(created);
    } catch (err) {
      setError(err.message);
    } finally {
      setGenerating(false);
    }
  }

  function handleSelect(item) {
    setActiveId(item.id);
    hydrateDraft(item);
    setError(null);
  }

  function updateSceneField(idx, field, value) {
    setDraftScenes((prev) =>
      prev.map((sc, i) => (i === idx ? { ...sc, [field]: value } : sc))
    );
  }

  function moveScene(idx, delta) {
    setDraftScenes((prev) => {
      const next = [...prev];
      const target = idx + delta;
      if (target < 0 || target >= next.length) return prev;
      [next[idx], next[target]] = [next[target], next[idx]];
      return next;
    });
  }

  function removeScene(idx) {
    setDraftScenes((prev) => prev.filter((_, i) => i !== idx));
  }

  async function handleSave({ regenerateCode = false } = {}) {
    if (!active) return;
    setError(null);
    setSaving(true);
    try {
      const updated = await updateExplainer(null, runId, active.id, {
        storyboard: { ...(active.storyboard || {}), scenes: draftScenes },
        manim_code: regenerateCode ? undefined : draftCode,
        use_latex: active.use_latex,
        regenerate_code: regenerateCode,
      });
      setExplainers((prev) => prev.map((e) => (e.id === updated.id ? updated : e)));
      hydrateDraft(updated);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleCopyCode() {
    try {
      await navigator.clipboard?.writeText(draftCode);
      setCopiedCode(true);
      window.setTimeout(() => setCopiedCode(false), 1600);
    } catch {
      // clipboard unavailable
    }
  }

  async function handleRenderVideo() {
    if (!active) return;
    setError(null);
    setRendering(true);
    try {
      const updated = await renderExplainer(null, runId, active.id, "low");
      setExplainers((prev) => prev.map((e) => (e.id === updated.id ? updated : e)));
    } catch (err) {
      setError(err.message);
    } finally {
      setRendering(false);
    }
  }

  async function handleDelete(id) {
    setError(null);
    try {
      await deleteExplainer(null, runId, id);
      const remaining = explainers.filter((e) => e.id !== id);
      setExplainers(remaining);
      if (activeId === id) {
        const next = remaining[0] || null;
        setActiveId(next?.id || null);
        hydrateDraft(next);
      }
    } catch (err) {
      setError(err.message);
    }
  }

  const curatedChunks = active?.storyboard?.curated_chunks || [];
  const curationMeta = active?.storyboard?.curation || null;

  return (
    <section style={{ display: "grid", gap: 16 }}>
      <div className="card" style={{ display: "grid", gap: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
          <div>
            <h3 style={{ margin: "0 0 4px", display: "flex", alignItems: "center", gap: 8 }}>
              <Clapperboard size={18} style={{ color: "var(--accent)" }} />
              Manim Video &amp; Code Explainer
            </h3>
            <p style={{ margin: 0, fontSize: "0.86rem", color: "var(--muted)" }}>
              Multi-agent pipeline: <strong>Chunk Curator</strong> picks the most visualizable chunks &rarr;{" "}
              <strong>Storyboard Director</strong> designs scenes &rarr; <strong>Code Architect</strong> writes
              AST-validated Manim CE Python.
            </p>
          </div>
          {explainers.length > 0 && (
            <select
              className="input"
              aria-label="Saved explainers"
              style={{ width: "auto", minWidth: 220, fontSize: "0.84rem" }}
              value={activeId || ""}
              onChange={(e) => {
                const found = explainers.find((x) => x.id === e.target.value);
                if (found) handleSelect(found);
              }}
            >
              {explainers.map((ex) => (
                <option key={ex.id} value={ex.id}>
                  {ex.title} ({ex.duration_seconds}s)
                </option>
              ))}
            </select>
          )}
        </div>

        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
          <select
            className="input"
            aria-label="Explainer scope"
            style={{ width: "auto", minWidth: 210, fontSize: "0.86rem" }}
            value={paperScope}
            onChange={(e) => setPaperScope(e.target.value)}
          >
            <option value="">All papers (curated chunks)</option>
            {papers.map((p, idx) => (
              <option key={p.paper_id || idx} value={p.paper_id || ""}>
                Paper {idx + 1}: {(p.title || "Untitled").slice(0, 48)}
              </option>
            ))}
          </select>

          <div className="segmented" role="group" aria-label="Explainer level">
            {LEVELS.map((lvl) => (
              <button
                key={lvl}
                type="button"
                className={`seg-btn ${level === lvl ? "active" : ""}`}
                style={{ textTransform: "capitalize" }}
                onClick={() => setLevel(lvl)}
              >
                {lvl}
              </button>
            ))}
          </div>

          <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.82rem", color: "var(--muted)", cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={useLatex}
              onChange={(e) => setUseLatex(e.target.checked)}
            />
            Use LaTeX (MathTex)
          </label>

          <button
            type="button"
            className="btn"
            style={{ marginLeft: "auto" }}
            disabled={generating}
            onClick={handleGenerate}
          >
            {generating ? <Loader2 size={15} className="spin-icon" /> : <Sparkles size={15} />}
            {generating ? "Curating & Generating..." : "Generate Storyboard & Code"}
          </button>
        </div>

        {error && (
          <div style={{ color: "var(--danger)", fontSize: "0.85rem" }}>{error}</div>
        )}
      </div>

      {loading ? (
        <div className="skeleton-card" aria-busy="true" />
      ) : !active ? (
        <div className="card" style={{ textAlign: "center", padding: 36, color: "var(--muted)" }}>
          <Film size={26} style={{ color: "var(--border-strong)", marginBottom: 8 }} />
          <p style={{ margin: 0 }}>
            No explainer generated yet. Click <strong>Generate Storyboard &amp; Code</strong> to let the
            agents curate the best paper chunks into a runnable Manim script.
          </p>
        </div>
      ) : (
        <>
          {curatedChunks.length > 0 && (
            <details className="card" style={{ padding: "14px 18px" }}>
              <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.9rem" }}>
                Curated Source Chunks ({curatedChunks.length} selected
                {curationMeta?.total_candidates ? ` of ${curationMeta.total_candidates}` : ""})
              </summary>
              {curationMeta?.rationale && (
                <p style={{ fontSize: "0.82rem", color: "var(--muted)", margin: "8px 0 10px" }}>
                  {curationMeta.rationale}
                </p>
              )}
              <div style={{ display: "grid", gap: 8 }}>
                {curatedChunks.map((ch, idx) => (
                  <div key={ch.chunk_id || idx} className="claim-row claim-supported">
                    <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>
                      {ch.title} <span className="badge">{ch.section}</span>
                    </div>
                    <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 2 }}>
                      {ch.excerpt}
                    </div>
                  </div>
                ))}
              </div>
            </details>
          )}

          <div className="card" style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <h3 style={{ margin: 0 }}>
                Storyboard ({draftScenes.length} scenes · {active.duration_seconds}s)
              </h3>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  style={{ padding: "6px 12px", fontSize: "0.82rem" }}
                  disabled={saving}
                  onClick={() => handleSave({ regenerateCode: true })}
                >
                  <RefreshCw size={13} /> Regenerate Script
                </button>
                <button
                  type="button"
                  className="icon-btn danger"
                  title="Delete explainer"
                  aria-label="Delete explainer"
                  onClick={() => handleDelete(active.id)}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            </div>

            <div style={{ display: "grid", gap: 10 }}>
              {draftScenes.map((sc, idx) => (
                <div key={sc.id || idx} className="explainer-scene-card">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flex: 1 }}>
                      <span className="badge">S{idx + 1}</span>
                      <input
                        className="input"
                        aria-label={`Scene ${idx + 1} title`}
                        style={{ padding: "5px 9px", fontSize: "0.88rem", fontWeight: 600 }}
                        value={sc.title || ""}
                        onChange={(e) => updateSceneField(idx, "title", e.target.value)}
                      />
                    </div>
                    <div style={{ display: "flex", gap: 4 }}>
                      <button type="button" className="icon-btn" aria-label={`Move scene ${idx + 1} up`} onClick={() => moveScene(idx, -1)} disabled={idx === 0}>
                        <ArrowUp size={13} />
                      </button>
                      <button type="button" className="icon-btn" aria-label={`Move scene ${idx + 1} down`} onClick={() => moveScene(idx, 1)} disabled={idx === draftScenes.length - 1}>
                        <ArrowDown size={13} />
                      </button>
                      <button type="button" className="icon-btn danger" aria-label={`Remove scene ${idx + 1}`} onClick={() => removeScene(idx)} disabled={draftScenes.length <= 1}>
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </div>
                  <div style={{ display: "grid", gap: 8 }}>
                    <textarea
                      className="input"
                      rows={2}
                      aria-label={`Scene ${idx + 1} narration`}
                      style={{ fontSize: "0.84rem" }}
                      value={sc.narration || ""}
                      onChange={(e) => updateSceneField(idx, "narration", e.target.value)}
                      placeholder="Narration..."
                    />
                    <input
                      className="input"
                      aria-label={`Scene ${idx + 1} visual plan`}
                      style={{ fontSize: "0.82rem", color: "var(--muted)" }}
                      value={sc.visual_plan || ""}
                      onChange={(e) => updateSceneField(idx, "visual_plan", e.target.value)}
                      placeholder="Visual plan..."
                    />
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="card" style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <h3 style={{ margin: 0, display: "flex", alignItems: "center", gap: 6 }}>
                  <Code2 size={17} style={{ color: "var(--accent)" }} /> Manim CE Script
                </h3>
                {active.validation_status === "valid" ? (
                  <span className="badge badge-ok" style={{ gap: 4 }}>
                    <ShieldCheck size={12} /> AST Valid ({active.scene_class})
                  </span>
                ) : (
                  <span className="badge badge-err" style={{ gap: 4 }}>
                    <ShieldAlert size={12} /> AST Invalid
                  </span>
                )}
              </div>

              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button type="button" className="btn btn-secondary" style={{ padding: "6px 11px", fontSize: "0.8rem" }} onClick={handleCopyCode}>
                  {copiedCode ? <Check size={13} /> : <Copy size={13} />}
                  {copiedCode ? "Copied" : "Copy Code"}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  style={{ padding: "6px 11px", fontSize: "0.8rem" }}
                  onClick={() => downloadExplainerScript(null, runId, active.id, active.title)}
                >
                  <Download size={13} /> Download .py
                </button>
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "6px 11px", fontSize: "0.8rem" }}
                  disabled={saving}
                  onClick={() => handleSave({ regenerateCode: false })}
                >
                  <Save size={13} /> {saving ? "Saving..." : "Save & Validate"}
                </button>
              </div>
            </div>

            {active.validation_errors?.length > 0 && (
              <div className="explainer-error-box" role="alert">
                {active.validation_errors.map((err, i) => (
                  <div key={i}>{err}</div>
                ))}
              </div>
            )}

            <textarea
              className="code-editor"
              aria-label="Manim Python code"
              rows={16}
              spellCheck={false}
              value={draftCode}
              onChange={(e) => setDraftCode(e.target.value)}
            />

            <details style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
              <summary style={{ cursor: "pointer", fontWeight: 500 }}>Run locally or in Google Colab</summary>
              <pre className="code-snippet">{`pip install manim\nmanim -pql explainer.py ${active.scene_class || "PaperExplainer"}`}</pre>
            </details>

            <div className="explainer-render-bar">
              {active.render_status === "ready" ? (
                <div style={{ display: "grid", gap: 8, width: "100%" }}>
                  <span className="badge badge-ok">Video ready</span>
                  <video controls style={{ width: "100%", borderRadius: 6, border: "1px solid var(--border)" }} src={getExplainerVideoUrl(runId, active.id)} />
                </div>
              ) : manimRenderEnabled ? (
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, width: "100%", flexWrap: "wrap" }}>
                  <span style={{ fontSize: "0.84rem", color: "var(--muted)" }}>
                    {active.render_status === "queued" || active.render_status === "rendering"
                      ? `Rendering in isolated Manim container (${active.render_status})...`
                      : active.render_status === "failed"
                      ? `Render failed: ${active.render_error || "unknown error"}`
                      : "Server-side isolated Manim MCP renderer is enabled."}
                  </span>
                  <button
                    type="button"
                    className="btn"
                    disabled={rendering || active.validation_status !== "valid" || active.render_status === "queued" || active.render_status === "rendering"}
                    onClick={handleRenderVideo}
                  >
                    <Film size={15} /> Render Video (MP4)
                  </button>
                </div>
              ) : (
                <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
                  <strong>Server-side MP4 rendering is off:</strong> Copy or download the <code>.py</code> script
                  above to render in Colab or locally. To enable in-app MP4 rendering later, run an isolated
                  Manim MCP Docker container and set <code>ENABLE_MCP_MANIM=true</code> + <code>MCP_MANIM_URL</code> in <code>llm/.env</code>.
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
