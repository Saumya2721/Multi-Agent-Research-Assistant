import { useState } from "react";
import { Check, Copy } from "lucide-react";
import StatusBadge from "./StatusBadge.jsx";

function coverageLabel(paper) {
  const covStatus = paper.source_coverage?.status;
  if (covStatus === "full_text") return { text: "Full Text", cls: "badge badge-ok" };
  if (covStatus === "partial_full_text") return { text: "Partial Full Text", cls: "badge badge-warn" };
  if (covStatus === "abstract_only" || paper.abstract_only) {
    return { text: "Abstract Only", cls: "badge badge-warn" };
  }
  return null;
}

export default function PaperCard({ paper, index }) {
  const [copiedApa, setCopiedApa] = useState(false);
  const cov = coverageLabel(paper);
  const claims = paper.claims || [];

  async function copyCitation() {
    if (!paper.citation_string) return;
    try {
      await navigator.clipboard?.writeText(paper.citation_string);
      setCopiedApa(true);
      window.setTimeout(() => setCopiedApa(false), 1600);
    } catch {
      // clipboard unavailable
    }
  }

  return (
    <details className="card" open={index < 3}>
      <summary style={{ cursor: "pointer", fontWeight: 600 }}>
        {index + 1}. {paper.title} ({paper.year || "n.d."})
      </summary>

      <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <span className="badge">{paper.source}</span>
        {cov && <span className={cov.cls}>{cov.text}</span>}
        {paper.source_coverage?.truncated && (
          <span className="badge">
            {paper.source_coverage.chars_analyzed || "?"}/{paper.source_coverage.chars_extracted || "?"} chars
          </span>
        )}
        {paper.url && (
          <a href={paper.url} target="_blank" rel="noreferrer" style={{ fontSize: "0.85rem" }}>
            View Source
          </a>
        )}
        {(paper.code_links || []).map((cl, idx) => {
          const extras = [
            cl.stars != null ? `★${cl.stars}` : null,
            cl.language || null,
            cl.license || null,
            cl.archived ? "archived" : null,
          ]
            .filter(Boolean)
            .join(" · ");
          return (
            <a
              key={idx}
              href={cl.url}
              target="_blank"
              rel="noreferrer"
              className="badge"
              title={`Code link (${cl.label}) — existence does not guarantee reproducibility`}
            >
              Code: {cl.repo} ({cl.label}){extras ? ` · ${extras}` : ""}
            </a>
          );
        })}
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

      {claims.length > 0 && (
        <details style={{ marginTop: 12 }} open={claims.some((c) => c.verification_status === "contradicted")}>
          <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: "0.9rem" }}>
            Verified Claims ({claims.length})
          </summary>
          <ul style={{ margin: "8px 0 0", paddingLeft: 0, display: "grid", gap: 8, fontSize: "0.88rem" }}>
            {claims.map((c, cIdx) => {
              const st = c.verification_status || "needs_review";
              return (
                <li key={c.claim_id || cIdx} className={`claim-row claim-${st}`}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <StatusBadge status={st} />
                    <span>{c.claim_text}</span>
                  </div>
                  {c.rationale && (
                    <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 3 }}>
                      {c.support_relation ? `${c.support_relation} · ` : ""}
                      {c.scope ? `scope: ${c.scope} · ` : ""}
                      {c.rationale}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </details>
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
        <div
          style={{
            marginTop: 12,
            paddingTop: 10,
            borderTop: "1px solid var(--border)",
            fontSize: "0.82rem",
            color: "var(--muted)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "flex-start",
            gap: 10,
          }}
        >
          <span><strong>APA:</strong> {paper.citation_string}</span>
          <button
            type="button"
            className="icon-btn"
            style={{ padding: "4px 8px", fontSize: "0.74rem", gap: 4, flexShrink: 0 }}
            onClick={copyCitation}
            title="Copy APA citation"
            aria-label="Copy APA citation"
          >
            {copiedApa ? <Check size={12} /> : <Copy size={12} />}
            {copiedApa ? "Copied" : "Copy"}
          </button>
        </div>
      )}
    </details>
  );
}
