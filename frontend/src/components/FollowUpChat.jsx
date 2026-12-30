import { useState } from "react";
import {
  Check,
  MessageSquare,
  Pencil,
  Plus,
  RotateCcw,
  Trash2,
  X,
} from "lucide-react";

const QUICK_CHIPS_BY_LEVEL = {
  beginner: [
    "Explain like I'm new",
    "Define key terms",
    "What should I read first?",
    "Real-world examples",
  ],
  intermediate: [
    "Compare methods",
    "Find contradictions",
    "Key limitations",
    "Suggest next papers",
  ],
  advanced: [
    "Compare assumptions",
    "Critique methodology",
    "Find contradictions",
    "Open research gaps",
  ],
};

export default function FollowUpChat({
  ragStatus,
  expertiseLevel = "intermediate",
  threads = [],
  activeThreadId = null,
  threadMemory = null,
  deletedThreadToast = null,
  messages = [],
  chatInput = "",
  onChatInputChange,
  onSubmit,
  onSelectThread,
  onCreateThread,
  onRenameThread,
  onDeleteThread,
  onUndoDeleteThread,
  onUndoLastTurn,
  onEditMessage,
  onQuickChip,
  loading = false,
}) {
  const [renamingId, setRenamingId] = useState(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [editingMsgId, setEditingMsgId] = useState(null);
  const [editDraft, setEditDraft] = useState("");
  const [showSummary, setShowSummary] = useState(false);

  function startRename(thread) {
    setRenamingId(thread.id);
    setRenameDraft(thread.title || "");
  }

  function commitRename(threadId) {
    const trimmed = renameDraft.trim();
    if (trimmed && onRenameThread) {
      onRenameThread(threadId, trimmed);
    }
    setRenamingId(null);
    setRenameDraft("");
  }

  function startEdit(msg) {
    setEditingMsgId(msg.id);
    setEditDraft(msg.content || "");
  }

  async function commitEdit(msgId) {
    const trimmed = editDraft.trim();
    if (!trimmed || !onEditMessage) return;
    await onEditMessage(msgId, trimmed);
    setEditingMsgId(null);
    setEditDraft("");
  }

  const estimatedTokens = threadMemory?.estimated_tokens ?? 0;
  const maxTokens = threadMemory?.max_total_tokens ?? 6000;
  const hasSummary = Boolean(threadMemory?.has_summary && threadMemory?.summary);
  const canUndoTurn = messages.length > 0 && !loading && Boolean(onUndoLastTurn);

  const quickChips = QUICK_CHIPS_BY_LEVEL[expertiseLevel] || QUICK_CHIPS_BY_LEVEL.intermediate;

  return (
    <section className="card">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 10,
          flexWrap: "wrap",
          marginBottom: 12,
        }}
      >
        <h3 style={{ margin: 0 }}>
          <MessageSquare size={18} style={{ verticalAlign: "text-bottom", marginRight: 6 }} />
          Follow-up Q&amp;A
        </h3>

        {ragStatus === "indexed" && threadMemory && (
          <div className="token-meter-wrap">
            <span className="token-meter-track" aria-hidden="true">
              <span
                className={`token-meter-fill ${
                  estimatedTokens / maxTokens >= 0.9
                    ? "err"
                    : estimatedTokens / maxTokens >= 0.7
                    ? "warn"
                    : ""
                }`}
                style={{ width: `${Math.min(100, Math.round((estimatedTokens / maxTokens) * 100))}%` }}
              />
            </span>
            <button
              type="button"
              className="badge"
              style={{ cursor: hasSummary ? "pointer" : "default" }}
              onClick={() => hasSummary && setShowSummary((v) => !v)}
              title={hasSummary ? "Toggle rolling summary preview" : "Estimated context token usage"}
            >
              {estimatedTokens} / {maxTokens} tokens
              {hasSummary ? " · Summary active" : ""}
            </button>
          </div>
        )}
      </div>

      {ragStatus !== "indexed" ? (
        <p style={{ color: "var(--muted)", marginBottom: 0 }}>
          Follow-up Q&amp;A is unavailable for this run (RAG status: {ragStatus}).
        </p>
      ) : (
        <>
          {deletedThreadToast && (
            <div className="undo-toast" role="status">
              <span>Deleted chat &ldquo;{deletedThreadToast.title}&rdquo;.</span>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: "4px 10px", fontSize: "0.8rem" }}
                onClick={onUndoDeleteThread}
              >
                <RotateCcw size={13} /> Undo
              </button>
            </div>
          )}

          {threads.length > 0 && (
            <div className="thread-bar" role="tablist" aria-label="Chat threads">
              {threads.map((t) => {
                const isActive = t.id === activeThreadId;
                const isRenaming = renamingId === t.id;

                return (
                  <div
                    key={t.id}
                    className={`thread-pill ${isActive ? "active" : ""}`}
                    role="tab"
                    aria-selected={isActive}
                  >
                    {isRenaming ? (
                      <>
                        <input
                          className="input"
                          style={{ padding: "2px 6px", fontSize: "0.8rem", width: 130 }}
                          value={renameDraft}
                          onChange={(e) => setRenameDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") commitRename(t.id);
                            if (e.key === "Escape") setRenamingId(null);
                          }}
                          autoFocus
                        />
                        <button
                          type="button"
                          className="thread-action-btn"
                          title="Save title"
                          onClick={() => commitRename(t.id)}
                        >
                          <Check size={13} />
                        </button>
                        <button
                          type="button"
                          className="thread-action-btn"
                          title="Cancel rename"
                          onClick={() => setRenamingId(null)}
                        >
                          <X size={13} />
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          style={{
                            background: "none",
                            border: "none",
                            color: "inherit",
                            cursor: "pointer",
                            padding: 0,
                            font: "inherit",
                          }}
                          onClick={() => onSelectThread && onSelectThread(t.id)}
                        >
                          {t.title}
                        </button>
                        {onRenameThread && (
                          <button
                            type="button"
                            className="thread-action-btn"
                            title="Rename chat"
                            aria-label={`Rename ${t.title}`}
                            onClick={() => startRename(t)}
                          >
                            <Pencil size={12} />
                          </button>
                        )}
                        {onDeleteThread && (
                          <button
                            type="button"
                            className="thread-action-btn"
                            title="Delete chat"
                            aria-label={`Delete ${t.title}`}
                            onClick={() => onDeleteThread(t)}
                          >
                            <Trash2 size={12} />
                          </button>
                        )}
                      </>
                    )}
                  </div>
                );
              })}
              {onCreateThread && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  style={{ padding: "5px 10px", fontSize: "0.8rem", whiteSpace: "nowrap" }}
                  onClick={onCreateThread}
                  disabled={loading}
                >
                  <Plus size={13} /> New Chat
                </button>
              )}
            </div>
          )}

          {showSummary && hasSummary && (
            <div
              style={{
                background: "var(--panel-alt)",
                border: "1px solid var(--border)",
                borderRadius: 8,
                padding: 10,
                marginBottom: 12,
                fontSize: "0.84rem",
                color: "var(--muted)",
              }}
            >
              <strong style={{ color: "var(--text)", display: "block", marginBottom: 4 }}>
                Rolling conversation summary
              </strong>
              <span style={{ whiteSpace: "pre-wrap" }}>{threadMemory.summary}</span>
            </div>
          )}

          {messages.length === 0 && (
            <div className="quick-chips">
              {quickChips.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  className="chip-btn"
                  disabled={loading}
                  onClick={() => {
                    if (onQuickChip) {
                      onQuickChip(chip);
                    } else if (onChatInputChange) {
                      onChatInputChange(chip);
                    }
                  }}
                >
                  {chip}
                </button>
              ))}
            </div>
          )}

          <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
            {messages.map((m) => {
              const isUser = m.role === "user";
              const isEditing = editingMsgId === m.id;

              return (
                <div
                  key={m.id}
                  style={{
                    background: isUser ? "var(--panel-alt)" : "transparent",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    padding: 12,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 8,
                    }}
                  >
                    <strong style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
                      {isUser ? "You" : "Assistant"}
                      {m.metadata?.edited ? " · edited" : ""}
                    </strong>
                    {isUser && onEditMessage && !isEditing && !loading && !String(m.id).startsWith("temp-") && (
                      <button
                        type="button"
                        className="icon-btn"
                        style={{ padding: "3px 7px", fontSize: "0.75rem", gap: 4 }}
                        aria-label="Edit message"
                        title="Edit message and regenerate reply"
                        onClick={() => startEdit(m)}
                      >
                        <Pencil size={12} /> Edit
                      </button>
                    )}
                  </div>

                  {isEditing ? (
                    <div style={{ marginTop: 8, display: "grid", gap: 8 }}>
                      <textarea
                        className="input"
                        rows={2}
                        value={editDraft}
                        onChange={(e) => setEditDraft(e.target.value)}
                        disabled={loading}
                      />
                      <div style={{ display: "flex", gap: 8 }}>
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "6px 12px", fontSize: "0.82rem" }}
                          disabled={loading || editDraft.trim().length < 2}
                          onClick={() => commitEdit(m.id)}
                        >
                          Save &amp; Regenerate
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: "6px 12px", fontSize: "0.82rem" }}
                          disabled={loading}
                          onClick={() => setEditingMsgId(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <p style={{ margin: "6px 0 0", whiteSpace: "pre-wrap" }}>{m.content}</p>
                  )}

                  {m.sources?.length > 0 && (
                    <details style={{ marginTop: 8, fontSize: "0.82rem", color: "var(--muted)" }}>
                      <summary style={{ cursor: "pointer" }}>Sources ({m.sources.length})</summary>
                      <ul>
                        {m.sources.map((s, idx) => (
                          <li key={idx}>
                            <strong>{s.title}</strong> — {s.section} ({Math.round(s.score * 100)}%)
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              );
            })}
            {loading && (
              <div className="thinking-bubble" role="status" aria-live="polite">
                <span className="badge-dot badge-pulse" style={{ color: "var(--accent)" }} />
                Searching verified paper chunks and drafting response...
              </div>
            )}
          </div>

          <form onSubmit={onSubmit} style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ flex: "1 1 260px" }}
              placeholder="Ask a follow-up question about these papers..."
              value={chatInput}
              onChange={(e) => onChatInputChange(e.target.value)}
              disabled={loading}
            />
            {canUndoTurn && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={onUndoLastTurn}
                title="Remove the last turn and restore prompt"
              >
                <RotateCcw size={15} /> Undo Turn
              </button>
            )}
            <button className="btn" type="submit" disabled={loading || !chatInput.trim()}>
              {loading ? "Thinking..." : "Ask"}
            </button>
          </form>
        </>
      )}
    </section>
  );
}
