export default function PaperCard({ paper, index }) {
  return (
    <details className="card" open={index < 3}>
      <summary style={{ cursor: "pointer", fontWeight: 600 }}>
        {index + 1}. {paper.title} ({paper.year || "n.d."})
      </summary>

      <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap" }}>
        <span className="badge">{paper.source}</span>
        {paper.abstract_only && <span className="badge badge-warn">Abstract Only</span>}
        {paper.url && (
          <a href={paper.url} target="_blank" rel="noreferrer" style={{ fontSize: "0.85rem" }}>
            View Source
          </a>
        )}
      </div>

      {paper.summary && (
        <div style={{ marginTop: 12, display: "grid", gap: 6, fontSize: "0.92rem" }}>
          <div><strong>TL;DR:</strong> {paper.summary.tldr || "N/A"}</div>
          <div><strong>Problem:</strong> {paper.summary.problem || "N/A"}</div>
          <div><strong>Method:</strong> {paper.summary.method || "N/A"}</div>
          <div><strong>Findings:</strong> {paper.summary.findings || "N/A"}</div>
          <div><strong>Limitations:</strong> {paper.summary.limitations || "N/A"}</div>
        </div>
      )}

      {paper.quotes?.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <strong>Verified Quotes</strong>
          {paper.quotes.map((q, qIdx) =>
            q.note ? (
              <div key={qIdx} style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                {q.note}
              </div>
            ) : (
              <blockquote key={qIdx} className="quote">
                "{q.quote}"
                <div style={{ fontSize: "0.78rem", marginTop: 4 }}>
                  — {q.section || "Unknown"}
                  {q.page_or_position ? ` / ${q.page_or_position}` : ""}
                </div>
              </blockquote>
            )
          )}
        </div>
      )}

      {paper.citation_string && (
        <div style={{ marginTop: 10, fontSize: "0.82rem", color: "var(--muted)" }}>
          <strong>APA:</strong> {paper.citation_string}
        </div>
      )}
    </details>
  );
}
