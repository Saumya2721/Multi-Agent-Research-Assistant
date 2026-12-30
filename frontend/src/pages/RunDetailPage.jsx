import { useState } from "react";
import {
  Archive,
  ArchiveRestore,
  ArrowLeft,
  BookOpen,
  Check,
  Clapperboard,
  Copy,
  Download,
  FileText,
  MessageSquare,
  Pin,
  PinOff,
  RefreshCw,
  RotateCw,
  Sparkles,
  Trash2,
} from "lucide-react";
import EvidenceSummaryBar from "../components/EvidenceSummaryBar.jsx";
import ExplainerPanel from "../components/ExplainerPanel.jsx";
import FollowUpChat from "../components/FollowUpChat.jsx";
import PaperCard from "../components/PaperCard.jsx";
import PipelineStepper from "../components/PipelineStepper.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { simplifyReport } from "../lib/api.js";

const LEVEL_OPTIONS = ["beginner", "intermediate", "advanced"];

export default function RunDetailPage({
  run,
  report,
  threads = [],
  activeThreadId = null,
  threadMemory = null,
  deletedThreadToast = null,
  messages,
  chatInput,
  chatLoading,
  error,
  backLabel = "Dashboard",
  manimRenderEnabled = false,
  onBack,
  onChatInputChange,
  onChatSubmit,
  onSelectThread,
  onCreateThread,
  onRenameThread,
  onDeleteThread,
  onUndoDeleteThread,
  onUndoLastTurn,
  onEditMessage,
  onQuickChip,
  onRetry,
  onRerun,
  onDownload,
  onTogglePin,
  onToggleArchive,
  onDelete,
}) {
  const [tab, setTab] = useState("report"); // "report" | "papers" | "chat"
  const [paperFilter, setPaperFilter] = useState("all");
  const [copiedSynth, setCopiedSynth] = useState(false);
  const [simplifiedView, setSimplifiedView] = useState(null);
  const [showSimplified, setShowSimplified] = useState(false);
  const [simplifying, setSimplifying] = useState(false);
  const [simplifyError, setSimplifyError] = useState(null);

  const [showCustomRerun, setShowCustomRerun] = useState(false);
  const [rerunTopic, setRerunTopic] = useState("");
  const [rerunDirection, setRerunDirection] = useState("");
  const [rerunLevel, setRerunLevel] = useState("intermediate");

  const activeLevel = run?.options?.expertise_level || "intermediate";
  const activeDirection = run?.options?.direction || "";
  const effectiveSimplified = simplifiedView || report?.structured_synthesis?.simplified_view || null;

  async function handleSimplify() {
    if (!run?.id) return;
    if (effectiveSimplified) {
      setShowSimplified((v) => !v);
      return;
    }
    setSimplifying(true);
    setSimplifyError(null);
    try {
      const res = await simplifyReport(null, run.id, false);
      setSimplifiedView(res);
      setShowSimplified(true);
    } catch (e) {
      setSimplifyError(e.message);
    } finally {
      setSimplifying(false);
    }
  }

  async function copySynthesis() {
    const text = report?.synthesis || report?.structured_synthesis?.summary_paragraph || "";
    if (!text) return;
    try {
      await navigator.clipboard?.writeText(text);
      setCopiedSynth(true);
      window.setTimeout(() => setCopiedSynth(false), 1600);
    } catch {
      // clipboard unavailable
    }
  }

  function handleEvidenceFilter(filterKey) {
    setPaperFilter(filterKey || "all");
    setTab("papers");
  }

  const filteredPapers = (report?.papers || []).filter((p) => {
    if (paperFilter === "all") return true;
    if (paperFilter === "full_text" || paperFilter === "partial_full_text") {
      return p.source_coverage?.status === paperFilter;
    }
    if (paperFilter === "abstract_only") {
      return p.source_coverage?.status === "abstract_only" || p.abstract_only || !p.source_coverage?.status;
    }
    return (p.claims || []).some((c) => c.verification_status === paperFilter);
  });

  function openCustomRerun() {
    setRerunTopic(run?.topic || "");
    setRerunDirection(activeDirection);
    setRerunLevel(activeLevel);
    setShowCustomRerun((v) => !v);
  }

  function submitCustomRerun(e) {
    e.preventDefault();
    if (!run?.id) return;
    onRerun(run.id, {
      topic: rerunTopic.trim() || run.topic,
      direction: rerunDirection.trim(),
      expertise_level: rerunLevel,
    });
    setShowCustomRerun(false);
  }

  return (
    <main className="main">
      <button
        type="button"
        className="btn btn-secondary"
        style={{ marginBottom: 16, padding: "7px 12px", fontSize: "0.86rem" }}
        onClick={onBack}
      >
        <ArrowLeft size={15} /> Back to {backLabel}
      </button>

      {error && (
        <div className="card" style={{ borderColor: "var(--danger)", color: "var(--danger)" }}>
          {error}
        </div>
      )}

      {run && (
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
            <div>
              <h2 style={{ margin: 0 }}>{run.topic}</h2>
              <div style={{ marginTop: 8, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <StatusBadge status={run.status} />
                <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>Stage: {run.stage}</span>
                <StatusBadge status={`rag:${run.rag_status}`} />
                <span className="badge" style={{ textTransform: "capitalize" }}>{activeLevel}</span>
                {activeDirection && <span className="badge">Focus: {activeDirection}</span>}
                {run.paper_count > 0 && <span className="badge">{run.paper_count} papers</span>}
              </div>
            </div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button className="btn btn-secondary" title={run.is_pinned ? "Unpin" : "Pin"} onClick={() => onTogglePin(run)}>
                {run.is_pinned ? <PinOff size={15} /> : <Pin size={15} />}
              </button>
              <button className="btn btn-secondary" title={run.is_archived ? "Unarchive" : "Archive"} onClick={() => onToggleArchive(run)}>
                {run.is_archived ? <ArchiveRestore size={15} /> : <Archive size={15} />}
              </button>
              {run.status === "succeeded" && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={simplifying}
                  onClick={handleSimplify}
                >
                  <Sparkles size={15} />{" "}
                  {simplifying
                    ? "Simplifying..."
                    : showSimplified && effectiveSimplified
                    ? "Show Original"
                    : "Simplify"}
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary"
                title="Re-run with custom direction and level"
                onClick={openCustomRerun}
              >
                <RotateCw size={15} /> Custom Re-run
              </button>
              {run.status === "failed" && (
                <button className="btn btn-secondary" onClick={() => onRetry(run.id)}>
                  <RefreshCw size={15} /> Retry
                </button>
              )}
              {run.status === "succeeded" && (
                <button className="btn btn-secondary" onClick={() => onDownload(run.id)}>
                  <Download size={15} /> Markdown
                </button>
              )}
              <button className="btn btn-danger" onClick={() => onDelete(run.id)}>
                <Trash2 size={15} />
              </button>
            </div>
          </div>
          {run.error_message && (
            <p style={{ color: "var(--danger)", marginBottom: 0 }}>{run.error_message}</p>
          )}
          <PipelineStepper status={run.status} stage={run.stage} />
          {simplifyError && (
            <p style={{ color: "var(--danger)", marginBottom: 0, fontSize: "0.86rem" }}>{simplifyError}</p>
          )}
          {showCustomRerun && (
            <form
              onSubmit={submitCustomRerun}
              style={{
                marginTop: 14,
                paddingTop: 14,
                borderTop: "1px solid var(--border)",
                display: "grid",
                gap: 10,
              }}
            >
              <strong style={{ fontSize: "0.9rem" }}>Custom Re-run</strong>
              <input
                className="input"
                aria-label="Re-run topic"
                value={rerunTopic}
                onChange={(e) => setRerunTopic(e.target.value)}
                placeholder="Topic..."
              />
              <input
                className="input"
                aria-label="Re-run direction"
                value={rerunDirection}
                onChange={(e) => setRerunDirection(e.target.value)}
                placeholder="Optional focus / direction (e.g., focus on memory efficiency or beginner intuition)..."
              />
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {LEVEL_OPTIONS.map((lvl) => (
                    <button
                      key={lvl}
                      type="button"
                      className={`filter-pill ${rerunLevel === lvl ? "active" : ""}`}
                      style={{ textTransform: "capitalize" }}
                      onClick={() => setRerunLevel(lvl)}
                    >
                      {lvl}
                    </button>
                  ))}
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ padding: "6px 12px", fontSize: "0.82rem" }}
                    onClick={() => setShowCustomRerun(false)}
                  >
                    Cancel
                  </button>
                  <button type="submit" className="btn" style={{ padding: "6px 12px", fontSize: "0.82rem" }}>
                    <RotateCw size={14} /> Start Re-run
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
      )}

      {report && (
        <>
          <div className="tab-bar">
            <button
              type="button"
              className={`tab-btn ${tab === "report" ? "active" : ""}`}
              onClick={() => setTab("report")}
            >
              <FileText size={15} /> Synthesis &amp; Report
            </button>
            <button
              type="button"
              className={`tab-btn ${tab === "papers" ? "active" : ""}`}
              onClick={() => setTab("papers")}
            >
              <BookOpen size={15} /> Papers &amp; Claims ({report.papers.length})
            </button>
            <button
              type="button"
              className={`tab-btn ${tab === "chat" ? "active" : ""}`}
              onClick={() => setTab("chat")}
            >
              <MessageSquare size={15} /> Follow-up Chat ({messages.length})
            </button>
            <button
              type="button"
              className={`tab-btn ${tab === "explainer" ? "active" : ""}`}
              onClick={() => setTab("explainer")}
            >
              <Clapperboard size={15} /> Explainer
            </button>
          </div>

          {tab === "report" && showSimplified && effectiveSimplified && (
            <section className="card" style={{ borderColor: "var(--accent)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h3 style={{ margin: 0, display: "flex", alignItems: "center", gap: 6 }}>
                  <Sparkles size={16} style={{ color: "var(--accent)" }} /> Simplified Explanation (Beginner View)
                </h3>
                <span className="badge">Derived from verified report</span>
              </div>
              <p style={{ lineHeight: 1.65, whiteSpace: "pre-wrap" }}>{effectiveSimplified.plain_summary}</p>
              {effectiveSimplified.analogies?.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Intuition &amp; Analogies</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.9rem" }}>
                    {effectiveSimplified.analogies.map((a, idx) => (
                      <li key={idx}>{a}</li>
                    ))}
                  </ul>
                </div>
              )}
              {effectiveSimplified.glossary?.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Key Terms Glossary</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.9rem" }}>
                    {effectiveSimplified.glossary.map((g, idx) => (
                      <li key={idx}>
                        <strong>{g.term}:</strong> {g.definition}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {effectiveSimplified.start_here?.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Where to Start</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.9rem", color: "var(--muted)" }}>
                    {effectiveSimplified.start_here.map((s, idx) => (
                      <li key={idx}>{s}</li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}

          {tab === "report" && !showSimplified && (report.synthesis || report.structured_synthesis?.summary_paragraph) && (
            <>
              <EvidenceSummaryBar papers={report.papers} onFilterPapers={handleEvidenceFilter} />
              <section className="card">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8 }}>
                  <h3 style={{ margin: 0 }}>Synthesis</h3>
                  <button
                    type="button"
                    className="icon-btn"
                    style={{ padding: "4px 9px", fontSize: "0.76rem", gap: 5 }}
                    onClick={copySynthesis}
                    title="Copy synthesis"
                  >
                    {copiedSynth ? <Check size={13} /> : <Copy size={13} />}
                    {copiedSynth ? "Copied" : "Copy"}
                  </button>
                </div>
                <p style={{ lineHeight: 1.68, whiteSpace: "pre-wrap", marginTop: 0 }}>
                  {report.synthesis || report.structured_synthesis?.summary_paragraph}
                </p>

              {report.structured_synthesis?.interpretation && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Interpretation (model synthesis)</strong>
                  <p style={{ margin: "4px 0 0", fontSize: "0.92rem", color: "var(--muted)" }}>
                    {report.structured_synthesis.interpretation}
                  </p>
                </div>
              )}

              {report.structured_synthesis?.disagreements?.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Disagreements &amp; Contradictions</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.9rem" }}>
                    {report.structured_synthesis.disagreements.map((d, idx) => (
                      <li key={idx}>{d}</li>
                    ))}
                  </ul>
                </div>
              )}

              {report.structured_synthesis?.research_gaps?.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Scoped Research Gaps</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.9rem", color: "var(--muted)" }}>
                    {report.structured_synthesis.research_gaps.map((g, idx) => (
                      <li key={idx}>{g}</li>
                    ))}
                  </ul>
                </div>
              )}

              {report.structured_synthesis?.learning_roadmap?.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Where to Start</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.9rem", color: "var(--muted)" }}>
                    {report.structured_synthesis.learning_roadmap.map((s, idx) => (
                      <li key={idx}>{s}</li>
                    ))}
                  </ul>
                </div>
              )}

              {report.structured_synthesis?.glossary?.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <strong style={{ fontSize: "0.88rem" }}>Key Terms Glossary</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.9rem" }}>
                    {report.structured_synthesis.glossary.map((g, idx) => (
                      <li key={idx}>
                        <strong>{g.term}:</strong> {g.definition}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {report.structured_synthesis?.search_scope_note && (
                <p style={{ margin: "12px 0 0", fontSize: "0.8rem", color: "var(--muted)" }}>
                  {report.structured_synthesis.search_scope_note}
                </p>
              )}

              {report.branch_statuses && Object.keys(report.branch_statuses).length > 0 && (
                <div style={{ marginTop: 12, display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {Object.entries(report.branch_statuses).map(([branch, status]) => (
                    <StatusBadge key={branch} status={`${branch}:${status}`} />
                  ))}
                </div>
              )}
              </section>
            </>
          )}

          {tab === "papers" && (
            <section>
              {paperFilter !== "all" && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 10,
                    marginBottom: 12,
                    fontSize: "0.84rem",
                    color: "var(--muted)",
                  }}
                >
                  <span>
                    Showing <strong>{filteredPapers.length}</strong> of {report.papers.length} papers filtered by{" "}
                    <span className="badge">{paperFilter}</span>
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ padding: "4px 10px", fontSize: "0.78rem" }}
                    onClick={() => setPaperFilter("all")}
                  >
                    Clear filter
                  </button>
                </div>
              )}
              {filteredPapers.length === 0 ? (
                <div className="card" style={{ textAlign: "center", color: "var(--muted)" }}>
                  No papers match this filter.
                </div>
              ) : (
                filteredPapers.map((p, idx) => (
                  <PaperCard key={p.paper_id || idx} paper={p} index={idx} />
                ))
              )}
            </section>
          )}

          {tab === "chat" && (
            <FollowUpChat
              ragStatus={report.rag_status}
              expertiseLevel={activeLevel}
              threads={threads}
              activeThreadId={activeThreadId}
              threadMemory={threadMemory}
              deletedThreadToast={deletedThreadToast}
              messages={messages}
              chatInput={chatInput}
              onChatInputChange={onChatInputChange}
              onSubmit={onChatSubmit}
              onSelectThread={onSelectThread}
              onCreateThread={onCreateThread}
              onRenameThread={onRenameThread}
              onDeleteThread={onDeleteThread}
              onUndoDeleteThread={onUndoDeleteThread}
              onUndoLastTurn={onUndoLastTurn}
              onEditMessage={onEditMessage}
              onQuickChip={onQuickChip}
              loading={chatLoading}
            />
          )}
          {tab === "explainer" && run && (
            <ExplainerPanel
              runId={run.id}
              papers={report.papers || []}
              defaultLevel={activeLevel}
              manimRenderEnabled={manimRenderEnabled}
            />
          )}
        </>
      )}
    </main>
  );
}
