const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

async function rawFetch(path, token, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: "include",
    headers,
  });
}

async function apiFetch(path, token, options = {}, allowRefresh = true) {
  let res = await rawFetch(path, token, options);

  // Silently rotate HttpOnly cookie session once on 401 for non-auth routes
  if (res.status === 401 && allowRefresh && !token && !path.startsWith("/auth/")) {
    const refreshRes = await rawFetch("/auth/refresh", null, { method: "POST" });
    if (refreshRes.ok) {
      res = await rawFetch(path, token, options);
    }
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (Array.isArray(data.detail)) {
        detail = data.detail.map((e) => e.msg || String(e)).join(" ");
      } else {
        detail = data.detail || detail;
      }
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

// ── Auth & Session (HttpOnly cookies) ─────────────────────────────────────────

export function signUp({ username, email, password, confirm_password }) {
  return apiFetch("/auth/signup", null, {
    method: "POST",
    body: JSON.stringify({ username, email, password, confirm_password }),
  }, false);
}

export function signIn({ email, password }) {
  return apiFetch("/auth/signin", null, {
    method: "POST",
    body: JSON.stringify({ email, password }),
  }, false);
}

export function signOut() {
  return apiFetch("/auth/signout", null, { method: "POST" }, false);
}

export function getMe() {
  return apiFetch("/auth/me", null, { method: "GET" }, true);
}

export function exchangeSession(accessToken, refreshToken = null) {
  return apiFetch("/auth/session", null, {
    method: "POST",
    body: JSON.stringify({ access_token: accessToken, refresh_token: refreshToken }),
  }, false);
}

export function resendVerification(email) {
  return apiFetch("/auth/resend-verification", null, {
    method: "POST",
    body: JSON.stringify({ email }),
  }, false);
}

export function forgotPassword(email) {
  return apiFetch("/auth/forgot-password", null, {
    method: "POST",
    body: JSON.stringify({ email }),
  }, false);
}

export function exchangeCode(code, codeVerifier = null) {
  return apiFetch("/auth/exchange-code", null, {
    method: "POST",
    body: JSON.stringify({ code, code_verifier: codeVerifier }),
  }, false);
}

export function resetPassword(newPassword, confirmPassword, recoveryToken = null) {
  return apiFetch("/auth/reset-password", recoveryToken, {
    method: "POST",
    body: JSON.stringify({
      new_password: newPassword,
      confirm_password: confirmPassword,
    }),
  }, false);
}

export function getGoogleAuthUrl(redirectTo = null) {
  const query = redirectTo ? `?redirect_to=${encodeURIComponent(redirectTo)}` : "";
  return apiFetch(`/auth/google${query}`, null, { method: "GET" }, false);
}

export function exchangeGoogleCode(code, codeVerifier = null) {
  return apiFetch("/auth/google/callback", null, {
    method: "POST",
    body: JSON.stringify({ code, code_verifier: codeVerifier }),
  }, false);
}

export function updateProfile(username) {
  return apiFetch("/auth/me", null, {
    method: "PATCH",
    body: JSON.stringify({ username }),
  });
}

// ── Research Runs & Reports ───────────────────────────────────────────────────

export function analyzeTopic(topic) {
  return apiFetch("/runs/analyze-topic", null, {
    method: "POST",
    body: JSON.stringify({ topic }),
  });
}

export function suggestSubtopics(topic, expertiseLevel = "intermediate", count = 5) {
  return apiFetch("/runs/suggest-subtopics", null, {
    method: "POST",
    body: JSON.stringify({ topic, expertise_level: expertiseLevel, count }),
  });
}

export function createRun(token, topic, maxPapers = null, extra = {}) {
  const payload = {
    topic,
    citation_style: "apa",
    expertise_level: extra.expertise_level || "intermediate",
    idempotency_key: crypto.randomUUID(),
  };
  if (maxPapers != null) {
    payload.max_papers = maxPapers;
  }
  if (extra.direction) {
    payload.direction = extra.direction;
  }
  return apiFetch("/runs", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function simplifyReport(token, runId, refresh = false) {
  const qs = refresh ? "?refresh=true" : "";
  return apiFetch(`/runs/${runId}/simplify${qs}`, token, {
    method: "POST",
  });
}

export async function uploadDocumentRun(file, { topic = "", expertise_level = "intermediate", direction = "" } = {}) {
  const form = new FormData();
  form.append("file", file);
  if (topic) form.append("topic", topic);
  form.append("expertise_level", expertise_level);
  if (direction) form.append("direction", direction);

  const res = await fetch(`${API_BASE}/runs/from-document`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json();
}

export function getConfigLimits() {
  return apiFetch("/config/limits", null, { method: "GET" }, false);
}

export function updateAdminSettings(patch) {
  return apiFetch("/admin/settings", null, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function listRuns(token, filters = {}) {
  const params = new URLSearchParams();
  params.set("limit", String(filters.limit || 30));
  if (filters.q) params.set("q", filters.q);
  if (filters.status) params.set("status", filters.status);
  if (filters.archived) params.set("archived", filters.archived);
  if (filters.tag) params.set("tag", filters.tag);
  return apiFetch(`/runs?${params.toString()}`, token);
}

export function updateRun(token, runId, patch) {
  return apiFetch(`/runs/${runId}`, token, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function rerunResearch(token, runId, options = {}) {
  return apiFetch(`/runs/${runId}/rerun`, token, {
    method: "POST",
    body: JSON.stringify(options),
  });
}

export function getRun(token, runId) {
  return apiFetch(`/runs/${runId}`, token);
}

export function getReport(token, runId) {
  return apiFetch(`/runs/${runId}/report`, token);
}

export async function downloadMarkdownReport(token, runId) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const res = await fetch(`${API_BASE}/runs/${runId}/report?format=markdown`, {
    credentials: "include",
    headers,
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

// ── Multi-Chat Threads & Short-Term Memory (Module M2) ────────────────────────

export function listThreads(token, runId) {
  return apiFetch(`/runs/${runId}/threads`, token);
}

export function createThread(token, runId, title = "New Chat") {
  return apiFetch(`/runs/${runId}/threads`, token, {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export function renameThread(token, runId, threadId, title) {
  return apiFetch(`/runs/${runId}/threads/${threadId}`, token, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function deleteThread(token, runId, threadId, permanent = false) {
  const qs = permanent ? "?permanent=true" : "";
  return apiFetch(`/runs/${runId}/threads/${threadId}${qs}`, token, {
    method: "DELETE",
  });
}

export function restoreThread(token, runId, threadId) {
  return apiFetch(`/runs/${runId}/threads/${threadId}/restore`, token, {
    method: "POST",
  });
}

export function listThreadMessages(token, runId, threadId) {
  return apiFetch(`/runs/${runId}/threads/${threadId}/messages`, token);
}

export function sendThreadChatQuestion(token, runId, threadId, question) {
  return apiFetch(`/runs/${runId}/threads/${threadId}/chat`, token, {
    method: "POST",
    body: JSON.stringify({ question }),
  });
}

export function undoLastTurn(token, runId, threadId) {
  return apiFetch(`/runs/${runId}/threads/${threadId}/last-turn`, token, {
    method: "DELETE",
  });
}

export function editAndRegenerateMessage(token, runId, threadId, messageId, content) {
  return apiFetch(`/runs/${runId}/threads/${threadId}/messages/${messageId}`, token, {
    method: "PATCH",
    body: JSON.stringify({ content }),
  });
}

export function getThreadMemory(token, runId, threadId) {
  return apiFetch(`/runs/${runId}/threads/${threadId}/memory`, token);
}

// ── Long-Term Research Memories (Module M3) ───────────────────────────────────

export function listMemories(token, filters = {}) {
  const params = new URLSearchParams();
  if (filters.kind) params.set("kind", filters.kind);
  if (filters.runId) params.set("run_id", filters.runId);
  if (filters.includeDisabled === false) params.set("include_disabled", "false");
  const qs = params.toString();
  return apiFetch(`/memories${qs ? `?${qs}` : ""}`, token);
}

export function createMemory(token, payload) {
  return apiFetch("/memories", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateMemory(token, memoryId, patch) {
  return apiFetch(`/memories/${memoryId}`, token, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function deleteMemory(token, memoryId) {
  return apiFetch(`/memories/${memoryId}`, token, {
    method: "DELETE",
  });
}

export async function downloadMemoriesExport(token) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const res = await fetch(`${API_BASE}/memories/export`, {
    credentials: "include",
    headers,
  });
  if (!res.ok) {
    let detail = `Failed to export memories (${res.status})`;
    try {
      const data = await res.json();
      if (data.detail) detail = data.detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "memories_export.json";
  a.click();
  URL.revokeObjectURL(url);
}

// ── Sprint 2: Research Objectives, Findings & Updates ─────────────────────────

export function listObjectives(token, status = "") {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return apiFetch(`/objectives${qs}`, token);
}

export function createObjective(token, payload) {
  return apiFetch("/objectives", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateObjective(token, objectiveId, patch) {
  return apiFetch(`/objectives/${objectiveId}`, token, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function pauseObjective(token, objectiveId) {
  return apiFetch(`/objectives/${objectiveId}/pause`, token, { method: "POST" });
}

export function resumeObjective(token, objectiveId) {
  return apiFetch(`/objectives/${objectiveId}/resume`, token, { method: "POST" });
}

export function archiveObjective(token, objectiveId) {
  return apiFetch(`/objectives/${objectiveId}/archive`, token, { method: "POST" });
}

export function runObjectiveNow(token, objectiveId) {
  return apiFetch(`/objectives/${objectiveId}/run-now`, token, { method: "POST" });
}

export function listFindings(token, filters = {}) {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.objectiveId) params.set("objective_id", filters.objectiveId);
  const qs = params.toString();
  return apiFetch(`/findings${qs ? `?${qs}` : ""}`, token);
}

export function searchFindings(token, query) {
  return apiFetch(`/findings/search?q=${encodeURIComponent(query)}`, token);
}

export function getFindingVersions(token, findingId) {
  return apiFetch(`/findings/${findingId}/versions`, token);
}

export function revokeFinding(token, findingId) {
  return apiFetch(`/findings/${findingId}/revoke`, token, { method: "POST" });
}

export function listUpdates(token, filters = {}) {
  const params = new URLSearchParams();
  if (filters.objectiveId) params.set("objective_id", filters.objectiveId);
  if (filters.unreadOnly) params.set("unread_only", "true");
  const qs = params.toString();
  return apiFetch(`/updates${qs ? `?${qs}` : ""}`, token);
}

export function markUpdateRead(token, updateId) {
  return apiFetch(`/updates/${updateId}/read`, token, { method: "POST" });
}

export function markAllUpdatesRead(token) {
  return apiFetch("/updates/read-all", token, { method: "POST" });
}

// ── Manim Code & Video Explainers (Module V3 / MC3) ───────────────────────────

export function listExplainers(token, runId) {
  return apiFetch(`/runs/${runId}/explainers`, token);
}

export function createExplainer(token, runId, payload = {}) {
  return apiFetch(`/runs/${runId}/explainers`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateExplainer(token, runId, explainerId, payload) {
  return apiFetch(`/runs/${runId}/explainers/${explainerId}`, token, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function renderExplainer(token, runId, explainerId, quality = "low") {
  return apiFetch(`/runs/${runId}/explainers/${explainerId}/render`, token, {
    method: "POST",
    body: JSON.stringify({ quality }),
  });
}

export function deleteExplainer(token, runId, explainerId) {
  return apiFetch(`/runs/${runId}/explainers/${explainerId}`, token, {
    method: "DELETE",
  });
}

export async function downloadExplainerScript(token, runId, explainerId, title = "explainer") {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const res = await fetch(`${API_BASE}/runs/${runId}/explainers/${explainerId}/script`, {
    headers,
    credentials: "include",
  });
  if (!res.ok) throw new Error("Failed to download Manim script.");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `explainer_${String(title).toLowerCase().replace(/[^a-z0-9]+/g, "_").slice(0, 40) || explainerId}.py`;
  a.click();
  URL.revokeObjectURL(url);
}

export function getExplainerVideoUrl(runId, explainerId) {
  return `${API_BASE}/runs/${runId}/explainers/${explainerId}/video`;
}
