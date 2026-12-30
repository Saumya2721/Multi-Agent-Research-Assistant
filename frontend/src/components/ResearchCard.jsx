import {
  Archive,
  ArchiveRestore,
  BookOpen,
  Download,
  Pin,
  PinOff,
  RefreshCw,
  Trash2,
} from "lucide-react";
import StatusBadge from "./StatusBadge.jsx";

function formatDate(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return "";
  }
}

export default function ResearchCard({
  run,
  onOpen,
  onTogglePin,
  onToggleArchive,
  onDownload,
  onRetry,
  onDelete,
}) {
  function handleCardKeyDown(e) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onOpen(run.id);
    }
  }

  return (
    <article
      className={`research-card ${run.is_pinned ? "pinned" : ""}`}
      role="button"
      tabIndex={0}
      style={{ cursor: "pointer" }}
      onClick={() => onOpen(run.id)}
      onKeyDown={handleCardKeyDown}
    >
      <div>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "flex-start" }}>
          <span className="research-card-title">
            {run.topic}
          </span>
          {run.is_pinned && (
            <Pin size={15} style={{ color: "var(--accent)", flexShrink: 0 }} title="Pinned" />
          )}
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10 }}>
          <StatusBadge status={run.status} />
          <StatusBadge status={`rag:${run.rag_status}`} />
          {run.paper_count > 0 && (
            <span className="badge">
              <BookOpen size={11} style={{ verticalAlign: "-1px", marginRight: 4 }} />
              {run.paper_count} {run.paper_count === 1 ? "paper" : "papers"}
            </span>
          )}
        </div>

        {run.tags?.length > 0 && (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
            {run.tags.map((tag) => (
              <span key={tag} className="badge" style={{ color: "var(--accent)" }}>
                #{tag}
              </span>
            ))}
          </div>
        )}

        {run.error_message && (
          <p style={{ color: "var(--danger)", fontSize: "0.8rem", margin: "8px 0 0" }}>
            {run.error_message.slice(0, 120)}
          </p>
        )}
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
          {formatDate(run.created_at)} · {run.stage}
        </span>

        <div style={{ display: "flex", gap: 4 }} onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            className="icon-btn"
            title={run.is_pinned ? "Unpin" : "Pin"}
            onClick={(e) => {
              e.stopPropagation();
              onTogglePin(run);
            }}
          >
            {run.is_pinned ? <PinOff size={14} /> : <Pin size={14} />}
          </button>
          <button
            type="button"
            className="icon-btn"
            title={run.is_archived ? "Unarchive" : "Archive"}
            onClick={(e) => {
              e.stopPropagation();
              onToggleArchive(run);
            }}
          >
            {run.is_archived ? <ArchiveRestore size={14} /> : <Archive size={14} />}
          </button>
          {run.status === "failed" && (
            <button
              type="button"
              className="icon-btn"
              title="Retry"
              onClick={(e) => {
                e.stopPropagation();
                onRetry(run.id);
              }}
            >
              <RefreshCw size={14} />
            </button>
          )}
          {run.status === "succeeded" && (
            <button
              type="button"
              className="icon-btn"
              title="Download Markdown"
              onClick={(e) => {
                e.stopPropagation();
                onDownload(run.id);
              }}
            >
              <Download size={14} />
            </button>
          )}
          <button
            type="button"
            className="icon-btn danger"
            title="Delete"
            onClick={(e) => {
              e.stopPropagation();
              onDelete(run.id);
            }}
          >
            <Trash2 size={14} />
          </button>
        </div>
      </div>
    </article>
  );
}
