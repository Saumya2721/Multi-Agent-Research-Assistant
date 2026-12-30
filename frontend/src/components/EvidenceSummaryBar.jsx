export default function EvidenceSummaryBar({ papers = [], onFilterPapers }) {
  if (!papers || papers.length === 0) return null;

  let fullText = 0;
  let partial = 0;
  let abstractOnly = 0;
  let supported = 0;
  let partialClaim = 0;
  let contradicted = 0;
  let needsReview = 0;

  for (const p of papers) {
    const cov = p.source_coverage?.status;
    if (cov === "full_text") fullText += 1;
    else if (cov === "partial_full_text") partial += 1;
    else abstractOnly += 1;

    for (const c of p.claims || []) {
      const st = c.verification_status;
      if (st === "supported") supported += 1;
      else if (st === "partially_supported") partialClaim += 1;
      else if (st === "contradicted") contradicted += 1;
      else needsReview += 1;
    }
  }

  const totalPapers = papers.length;
  const totalClaims = supported + partialClaim + contradicted + needsReview;

  return (
    <div className="evidence-summary-grid" aria-label="Evidence coverage and claim verification overview">
      <div className="evidence-box">
        <div className="evidence-box-head">
          <span>Source Coverage</span>
          <span className="evidence-total">{totalPapers} {totalPapers === 1 ? "paper" : "papers"}</span>
        </div>
        <div className="coverage-meter" role="img" aria-label={`${fullText} full text, ${partial} partial, ${abstractOnly} abstract only`}>
          {fullText > 0 && <span className="meter-seg seg-ok" style={{ width: `${(fullText / totalPapers) * 100}%` }} />}
          {partial > 0 && <span className="meter-seg seg-warn" style={{ width: `${(partial / totalPapers) * 100}%` }} />}
          {abstractOnly > 0 && <span className="meter-seg seg-muted" style={{ width: `${(abstractOnly / totalPapers) * 100}%` }} />}
        </div>
        <div className="evidence-legend">
          <button type="button" className="legend-btn" onClick={() => onFilterPapers?.("full_text")}>
            <i className="dot dot-ok" aria-hidden="true" /> Full text <strong>{fullText}</strong>
          </button>
          <button type="button" className="legend-btn" onClick={() => onFilterPapers?.("partial_full_text")}>
            <i className="dot dot-warn" aria-hidden="true" /> Partial <strong>{partial}</strong>
          </button>
          <button type="button" className="legend-btn" onClick={() => onFilterPapers?.("abstract_only")}>
            <i className="dot dot-muted" aria-hidden="true" /> Abstract <strong>{abstractOnly}</strong>
          </button>
        </div>
      </div>

      {totalClaims > 0 && (
        <div className="evidence-box">
          <div className="evidence-box-head">
            <span>Claim Verification</span>
            <span className="evidence-total">{totalClaims} {totalClaims === 1 ? "claim" : "claims"}</span>
          </div>
          <div className="coverage-meter" role="img" aria-label={`${supported} supported, ${partialClaim} partial, ${contradicted} contradicted, ${needsReview} review`}>
            {supported > 0 && <span className="meter-seg seg-ok" style={{ width: `${(supported / totalClaims) * 100}%` }} />}
            {partialClaim > 0 && <span className="meter-seg seg-warn" style={{ width: `${(partialClaim / totalClaims) * 100}%` }} />}
            {contradicted > 0 && <span className="meter-seg seg-err" style={{ width: `${(contradicted / totalClaims) * 100}%` }} />}
            {needsReview > 0 && <span className="meter-seg seg-muted" style={{ width: `${(needsReview / totalClaims) * 100}%` }} />}
          </div>
          <div className="evidence-legend">
            <button type="button" className="legend-btn" onClick={() => onFilterPapers?.("supported")}>
              <i className="dot dot-ok" aria-hidden="true" /> Supported <strong>{supported}</strong>
            </button>
            <button type="button" className="legend-btn" onClick={() => onFilterPapers?.("contradicted")}>
              <i className="dot dot-err" aria-hidden="true" /> Contradicted <strong>{contradicted}</strong>
            </button>
            <button type="button" className="legend-btn" onClick={() => onFilterPapers?.("all")}>
              View all &rarr;
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
