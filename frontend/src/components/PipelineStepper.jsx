import { Check, Circle, Loader2, XCircle } from "lucide-react";

const STAGES = [
  { key: "queued", label: "Queued" },
  { key: "retrieve", label: "Plan & Retrieve" },
  { key: "fulltext", label: "Read Full Text" },
  { key: "verify", label: "Summarize & Verify" },
  { key: "index", label: "Index & Format" },
];

function resolveStageIndex(status, stage) {
  if (status === "succeeded") return STAGES.length;
  const s = String(stage || status || "").toLowerCase();
  if (!s || s === "queued" || s === "starting") return 0;
  if (s.includes("query") || s.includes("plan") || s.includes("retriev") || s.includes("search")) return 1;
  if (s.includes("full") || s.includes("fetch") || s.includes("pdf") || s.includes("document")) return 2;
  if (s.includes("summar") || s.includes("quote") || s.includes("claim") || s.includes("verif")) return 3;
  if (s.includes("index") || s.includes("rag") || s.includes("parallel") || s.includes("format") || s.includes("synth")) return 4;
  return 1;
}

export default function PipelineStepper({ status, stage }) {
  const isFailed = status === "failed";
  const isComplete = status === "succeeded";
  const activeIdx = resolveStageIndex(status, stage);
  const progressPct = isComplete
    ? 100
    : Math.max(8, Math.round(((activeIdx + (isFailed ? 0 : 0.4)) / STAGES.length) * 100));

  return (
    <div className="pipeline-stepper" aria-label="Research progress">
      <div className="pipeline-progress-track" role="progressbar" aria-valuenow={progressPct} aria-valuemin={0} aria-valuemax={100}>
        <div
          className={`pipeline-progress-fill ${isFailed ? "is-failed" : isComplete ? "is-complete" : ""}`}
          style={{ width: `${progressPct}%` }}
        />
      </div>
      <ol className="pipeline-steps">
        {STAGES.map((step, idx) => {
          const state = isComplete || idx < activeIdx
            ? "done"
            : idx === activeIdx
            ? isFailed
              ? "failed"
              : "active"
            : "pending";
          return (
            <li key={step.key} className={`pipeline-step ${state}`}>
              <span className="pipeline-step-icon" aria-hidden="true">
                {state === "done" ? (
                  <Check size={12} strokeWidth={2.5} />
                ) : state === "failed" ? (
                  <XCircle size={13} />
                ) : state === "active" ? (
                  <Loader2 size={12} className="spin-icon" />
                ) : (
                  <Circle size={8} />
                )}
              </span>
              <span className="pipeline-step-label">{step.label}</span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
