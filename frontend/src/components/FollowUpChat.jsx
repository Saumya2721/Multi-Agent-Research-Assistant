import { MessageSquare } from "lucide-react";

export default function FollowUpChat({
  ragStatus,
  messages,
  chatInput,
  onChatInputChange,
  onSubmit,
  loading,
}) {
  return (
    <section className="card">
      <h3 style={{ marginTop: 0 }}>
        <MessageSquare size={18} style={{ verticalAlign: "text-bottom", marginRight: 6 }} />
        Follow-up Q&A
      </h3>

      {ragStatus !== "indexed" ? (
        <p style={{ color: "var(--muted)", marginBottom: 0 }}>
          Follow-up Q&A is unavailable for this run (RAG status: {ragStatus}).
        </p>
      ) : (
        <>
          <div style={{ display: "grid", gap: 10, marginBottom: 14 }}>
            {messages.map((m) => (
              <div
                key={m.id}
                style={{
                  background: m.role === "user" ? "var(--panel-alt)" : "transparent",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: 12,
                }}
              >
                <strong style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
                  {m.role === "user" ? "You" : "Assistant"}
                </strong>
                <p style={{ margin: "6px 0 0", whiteSpace: "pre-wrap" }}>{m.content}</p>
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
            ))}
          </div>
          <form onSubmit={onSubmit} style={{ display: "flex", gap: 10 }}>
            <input
              className="input"
              placeholder="Ask a follow-up question about these papers..."
              value={chatInput}
              onChange={(e) => onChatInputChange(e.target.value)}
              disabled={loading}
            />
            <button className="btn" type="submit" disabled={loading || !chatInput.trim()}>
              {loading ? "Thinking..." : "Ask"}
            </button>
          </form>
        </>
      )}
    </section>
  );
}
