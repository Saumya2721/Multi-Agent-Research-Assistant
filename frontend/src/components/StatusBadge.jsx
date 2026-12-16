export default function StatusBadge({ status }) {
  const isOk = status === "succeeded" || status === "indexed" || status === "rag:indexed";
  const isErr = status === "failed" || status === "rag:failed";
  const cls = isOk ? "badge badge-ok" : isErr ? "badge badge-err" : "badge badge-warn";
  return <span className={cls}>{status}</span>;
}
