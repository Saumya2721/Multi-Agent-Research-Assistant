const OK_STATUSES = new Set([
  "succeeded",
  "indexed",
  "rag:indexed",
  "completed",
  "supported",
  "full_text",
  "healthy",
]);
const ERR_STATUSES = new Set(["failed", "rag:failed", "contradicted", "error"]);
const NEUTRAL_STATUSES = new Set([
  "skipped",
  "rag:skipped",
  "not_applicable",
  "paused",
  "archived",
]);

export default function StatusBadge({ status }) {
  const value = status || "unknown";
  const normalized = value.includes(":") ? value.split(":").slice(1).join(":") : value;
  let cls = "badge badge-dot badge-warn";
  if (value === "running" || value === "queued") {
    cls = "badge badge-dot badge-pulse badge-warn";
  } else if (OK_STATUSES.has(value) || OK_STATUSES.has(normalized)) {
    cls = "badge badge-dot badge-ok";
  } else if (ERR_STATUSES.has(value) || ERR_STATUSES.has(normalized)) {
    cls = "badge badge-dot badge-err";
  } else if (NEUTRAL_STATUSES.has(value) || NEUTRAL_STATUSES.has(normalized)) {
    cls = "badge";
  }
  return <span className={cls}>{value}</span>;
}
