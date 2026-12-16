const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

async function apiFetch(path, token, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(options.headers || {}),
    },
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }

  if (res.status === 204) {
    return undefined;
  }
  return res.json();
}

export function createRun(token, topic, maxPapers) {
  return apiFetch("/runs", token, {
    method: "POST",
    body: JSON.stringify({
      topic,
      max_papers: maxPapers,
      citation_style: "apa",
      idempotency_key: crypto.randomUUID(),
    }),
  });
}

export function listRuns(token) {
  return apiFetch("/runs?limit=30", token);
}

export function getRun(token, runId) {
  return apiFetch(`/runs/${runId}`, token);
}

export function getReport(token, runId) {
  return apiFetch(`/runs/${runId}/report`, token);
}

export async function downloadMarkdownReport(token, runId) {
  const res = await fetch(`${API_BASE}/runs/${runId}/report?format=markdown`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    throw new Error(`Failed to download report (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `research_${runId.slice(0, 8)}.md`;
  a.click();
  URL.revokeObjectURL(url);
}

export function retryRun(token, runId) {
  return apiFetch(`/runs/${runId}/retry`, token, { method: "POST" });
}

export function deleteRun(token, runId) {
  return apiFetch(`/runs/${runId}`, token, { method: "DELETE" });
}

export function listMessages(token, runId) {
  return apiFetch(`/runs/${runId}/messages`, token);
}

export function sendChatQuestion(token, runId, question) {
  return apiFetch(`/runs/${runId}/chat`, token, {
    method: "POST",
    body: JSON.stringify({ question }),
  });
}
