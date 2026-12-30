import { useEffect, useRef, useState } from "react";
import { Loader2, Plus, RefreshCw, Search, Sparkles, Upload, X } from "lucide-react";
import ResearchCard from "../components/ResearchCard.jsx";
import { analyzeTopic, suggestSubtopics, uploadDocumentRun } from "../lib/api.js";

const LEVELS = [
  { key: "beginner", label: "Beginner" },
  { key: "intermediate", label: "Intermediate" },
  { key: "advanced", label: "Advanced" },
];

const FILTERS = [
  { key: "all", label: "All", archived: "false", status: "" },
  { key: "running", label: "Active", archived: "false", status: "running" },
  { key: "succeeded", label: "Completed", archived: "false", status: "succeeded" },
  { key: "failed", label: "Failed", archived: "false", status: "failed" },
  { key: "archived", label: "Archived", archived: "true", status: "" },
];

export default function DashboardPage({
  runs,
  loading,
  error,
  maxPapersLimit = 4,
  isAdmin = false,
  onUpdateMaxPapersLimit,
  onCreateRun,
  onOpenRun,
  onTogglePin,
  onToggleArchive,
  onDownload,
  onRetry,
  onDelete,
  onFilterChange,
}) {
  const [topic, setTopic] = useState("");
  const [expertiseLevel, setExpertiseLevel] = useState("intermediate");
  const [maxPapers, setMaxPapers] = useState(maxPapersLimit);
  const [submitting, setSubmitting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState(null);
  const fileInputRef = useRef(null);

  // Broad-topic refinement card state
  const [refinement, setRefinement] = useState(null); // { topic, reason }
  const [subtopics, setSubtopics] = useState([]);
  const [subtopicsLoading, setSubtopicsLoading] = useState(false);
  const [selectedSubtopic, setSelectedSubtopic] = useState("");
  const [customDirection, setCustomDirection] = useState("");

  useEffect(() => {
    setMaxPapers(maxPapersLimit);
  }, [maxPapersLimit]);

  const [searchInput, setSearchInput] = useState("");
  const [activeFilter, setActiveFilter] = useState("all");
  const debounceRef = useRef(null);

  useEffect(() => {
    if (debounceRef.current) window.clearTimeout(debounceRef.current);
    debounceRef.current = window.setTimeout(() => {
      const f = FILTERS.find((item) => item.key === activeFilter) || FILTERS[0];
      onFilterChange({
        q: searchInput.trim() || undefined,
        status: f.status || undefined,
        archived: f.archived,
      });
    }, 300);
    return () => {
      if (debounceRef.current) window.clearTimeout(debounceRef.current);
    };
  }, [searchInput, activeFilter, onFilterChange]);

  async function loadSubtopics(targetTopic, level) {
    setSubtopicsLoading(true);
    try {
      const res = await suggestSubtopics(targetTopic, level, 5);
      setSubtopics(res?.subtopics || []);
    } catch {
      setSubtopics([]);
    } finally {
      setSubtopicsLoading(false);
    }
  }

  async function launchRun(targetTopic, direction = "") {
    setSubmitting(true);
    try {
      await onCreateRun(targetTopic, maxPapers, {
        expertise_level: expertiseLevel,
        direction: direction.trim() || undefined,
      });
      setTopic("");
      setRefinement(null);
      setSubtopics([]);
      setSelectedSubtopic("");
      setCustomDirection("");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleFileChange(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadError(null);
    setUploading(true);
    try {
      const created = await uploadDocumentRun(file, {
        topic: topic.trim(),
        expertise_level: expertiseLevel,
      });
      setTopic("");
      onOpenRun(created.id);
    } catch (err) {
      setUploadError(err.message);
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  }

  async function handleSubmit(e) {
    e.preventDefault();
    const cleaned = topic.trim();
    if (!cleaned) return;
    setSubmitting(true);
    try {
      const check = await analyzeTopic(cleaned);
      if (check?.is_broad) {
        setRefinement({ topic: cleaned, reason: check.reason });
        setSelectedSubtopic("");
        setCustomDirection("");
        setSubmitting(false);
        // Auto-generate subtopics immediately while letting the user pick, write manually, or skip
        loadSubtopics(cleaned, expertiseLevel);
        return;
      }
    } catch {
      // If breadth check fails, never block starting the run
    }
    await launchRun(cleaned, "");
  }

  return (
    <main className="dashboard-container">
      <div style={{ marginBottom: 20 }}>
        <h1 style={{ margin: "0 0 6px" }}>Research Dashboard</h1>
        <p style={{ margin: 0, color: "var(--muted)", fontSize: "0.94rem" }}>
          Start a new literature review, upload a PDF, or inspect any saved research card.
        </p>
      </div>

      {runs.length > 0 && (
        <section className="stats-strip" aria-label="Workspace summary">
          <button
            type="button"
            className={`stat-tile ${activeFilter === "all" ? "active" : ""}`}
            onClick={() => setActiveFilter("all")}
          >
            <span className="stat-label">Shown Reviews</span>
            <span className="stat-value">{runs.length}</span>
          </button>
          <button
            type="button"
            className={`stat-tile ${activeFilter === "running" ? "active" : ""}`}
            onClick={() => setActiveFilter("running")}
          >
            <span className="stat-label">Active</span>
            <span className="stat-value">
              {runs.filter((r) => r.status === "running" || r.status === "queued").length}
            </span>
          </button>
          <button
            type="button"
            className={`stat-tile ${activeFilter === "succeeded" ? "active" : ""}`}
            onClick={() => setActiveFilter("succeeded")}
          >
            <span className="stat-label">Completed</span>
            <span className="stat-value">
              {runs.filter((r) => r.status === "succeeded").length}
            </span>
          </button>
          <button
            type="button"
            className="stat-tile"
            onClick={() => setActiveFilter("succeeded")}
          >
            <span className="stat-label">Indexed for Chat</span>
            <span className="stat-value">
              {runs.filter((r) => r.rag_status === "indexed").length}
            </span>
          </button>
        </section>
      )}

      <form onSubmit={handleSubmit} className="card" style={{ display: "grid", gap: 12 }}>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <input
            className="input"
            style={{ flex: 1, minWidth: 240 }}
            placeholder="Start new research (e.g., retrieval-augmented generation)..."
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
          />
          <button className="btn" type="submit" disabled={submitting || !topic.trim()}>
            {submitting ? <Loader2 size={16} /> : <Plus size={16} />}
            New Research
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,application/pdf"
            aria-label="Upload PDF"
            style={{ display: "none" }}
            onChange={handleFileChange}
          />
          <button
            type="button"
            className="btn btn-secondary"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            title="Analyze your own PDF through the verified-claims pipeline"
          >
            {uploading ? <Loader2 size={16} /> : <Upload size={16} />}
            {uploading ? "Uploading PDF..." : "Upload PDF"}
          </button>
        </div>
        {uploadError && (
          <p style={{ margin: 0, fontSize: "0.84rem", color: "var(--danger)" }}>{uploadError}</p>
        )}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span style={{ fontSize: "0.8rem", color: "var(--muted)" }}>Level:</span>
            <div className="segmented" role="group" aria-label="Reading level">
              {LEVELS.map((lvl) => (
                <button
                  key={lvl.key}
                  type="button"
                  aria-pressed={expertiseLevel === lvl.key}
                  className={`seg-btn ${expertiseLevel === lvl.key ? "active" : ""}`}
                  onClick={() => setExpertiseLevel(lvl.key)}
                >
                  {lvl.label}
                </button>
              ))}
            </div>
          </div>

          {isAdmin ? (
            <label style={{ fontSize: "0.82rem", color: "var(--muted)", display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <span>Max Papers (admin): <strong>{maxPapers}</strong></span>
              <input
                type="range"
                min={1}
                max={15}
                value={maxPapers}
                onChange={(e) => setMaxPapers(Number(e.target.value))}
                style={{ width: 180 }}
              />
              {onUpdateMaxPapersLimit && maxPapers !== maxPapersLimit && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  style={{ padding: "4px 10px", fontSize: "0.78rem" }}
                  onClick={() => onUpdateMaxPapersLimit(maxPapers)}
                >
                  Save default
                </button>
              )}
            </label>
          ) : (
            <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
              Max Papers: <strong>{maxPapersLimit}</strong> (admin-controlled)
            </span>
          )}
        </div>
      </form>

      {refinement && (
        <section
          className="card"
          style={{ borderColor: "var(--accent)", display: "grid", gap: 12 }}
          aria-label="Topic refinement"
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10 }}>
            <div>
              <strong style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Sparkles size={15} style={{ color: "var(--accent)" }} />
                &ldquo;{refinement.topic}&rdquo; is a broad topic
              </strong>
              <p style={{ margin: "4px 0 0", fontSize: "0.84rem", color: "var(--muted)" }}>
                {refinement.reason} Pick a suggested subtopic, write your own direction, or run a broad overview anyway.
              </p>
            </div>
            <button
              type="button"
              className="icon-btn"
              aria-label="Close refinement"
              onClick={() => setRefinement(null)}
            >
              <X size={14} />
            </button>
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
              Suggested subtopics ({expertiseLevel})
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              style={{ padding: "4px 10px", fontSize: "0.78rem" }}
              disabled={subtopicsLoading}
              onClick={() => loadSubtopics(refinement.topic, expertiseLevel)}
            >
              <RefreshCw size={12} /> {subtopicsLoading ? "Generating..." : "Regenerate"}
            </button>
          </div>

          {subtopicsLoading ? (
            <div style={{ fontSize: "0.84rem", color: "var(--muted)" }}>
              <Loader2 size={14} style={{ verticalAlign: "text-bottom", marginRight: 6 }} />
              Generating popular subtopics for &ldquo;{refinement.topic}&rdquo;...
            </div>
          ) : (
            subtopics.length > 0 && (
              <div style={{ display: "grid", gap: 6 }}>
                {subtopics.map((st, idx) => {
                  const active = selectedSubtopic === st.title;
                  return (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => setSelectedSubtopic(active ? "" : st.title)}
                      style={{
                        textAlign: "left",
                        background: active ? "var(--accent-soft)" : "var(--panel-alt)",
                        border: `1px solid ${active ? "var(--accent)" : "var(--border)"}`,
                        borderRadius: 8,
                        padding: "8px 12px",
                        color: "var(--text)",
                        cursor: "pointer",
                      }}
                    >
                      <strong style={{ display: "block", fontSize: "0.88rem" }}>{st.title}</strong>
                      {st.why && (
                        <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{st.why}</span>
                      )}
                    </button>
                  );
                })}
              </div>
            )
          )}

          <input
            className="input"
            placeholder="Or write your own focus / direction (optional)..."
            value={customDirection}
            onChange={(e) => setCustomDirection(e.target.value)}
          />

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "flex-end" }}>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={submitting}
              onClick={() => launchRun(refinement.topic, "")}
            >
              Run broad overview anyway
            </button>
            <button
              type="button"
              className="btn"
              disabled={submitting}
              onClick={() =>
                launchRun(selectedSubtopic || refinement.topic, customDirection)
              }
            >
              <Plus size={15} /> Start Research
            </button>
          </div>
        </section>
      )}

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
          marginBottom: 16,
        }}
      >
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              className={`filter-pill ${activeFilter === f.key ? "active" : ""}`}
              onClick={() => setActiveFilter(f.key)}
            >
              {f.label}
            </button>
          ))}
        </div>

        <div style={{ position: "relative", minWidth: 240 }}>
          <Search
            size={15}
            style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", color: "var(--muted)" }}
          />
          <input
            className="input"
            style={{ paddingLeft: 32, fontSize: "0.88rem" }}
            placeholder="Search research topics..."
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
          />
        </div>
      </div>

      {error && (
        <div className="card" style={{ borderColor: "var(--danger)", color: "var(--danger)" }}>
          {error}
        </div>
      )}

      {loading ? (
        <div className="cards-grid" aria-busy="true" aria-label="Loading research runs">
          <div className="skeleton-card" />
          <div className="skeleton-card" />
          <div className="skeleton-card" />
        </div>
      ) : runs.length === 0 ? (
        <div className="card" style={{ textAlign: "center", padding: 40, color: "var(--muted)" }}>
          {searchInput.trim()
            ? "No matching research found for that search."
            : activeFilter === "archived"
            ? "No archived research cards."
            : "No research runs yet. Submit a topic above to create your first card!"}
        </div>
      ) : (
        <div className="cards-grid">
          {runs.map((run) => (
            <ResearchCard
              key={run.id}
              run={run}
              onOpen={onOpenRun}
              onTogglePin={onTogglePin}
              onToggleArchive={onToggleArchive}
              onDownload={onDownload}
              onRetry={onRetry}
              onDelete={onDelete}
            />
          ))}
        </div>
      )}
    </main>
  );
}
