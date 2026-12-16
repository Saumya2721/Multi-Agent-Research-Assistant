import { useEffect, useState } from "react";
import {
  BookOpen,
  Download,
  Loader2,
  LogOut,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
import FollowUpChat from "./components/FollowUpChat.jsx";
import PaperCard from "./components/PaperCard.jsx";
import StatusBadge from "./components/StatusBadge.jsx";
import {
  createRun,
  deleteRun,
  downloadMarkdownReport,
  getReport,
  getRun,
  listMessages,
  listRuns,
  retryRun,
  sendChatQuestion,
} from "./lib/api.js";
import { isSupabaseConfigured, supabase } from "./lib/supabase.js";

export default function App() {
  const [session, setSession] = useState(null);
  const [authEmail, setAuthEmail] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authMode, setAuthMode] = useState("signin");
  const [authError, setAuthError] = useState(null);

  const [runs, setRuns] = useState([]);
  const [activeRunId, setActiveRunId] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("run");
  });
  const [activeRun, setActiveRun] = useState(null);
  const [report, setReport] = useState(null);
  const [messages, setMessages] = useState([]);

  const [topic, setTopic] = useState("");
  const [maxPapers, setMaxPapers] = useState(8);
  const [submitting, setSubmitting] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!supabase) return;
    supabase.auth.getSession().then(({ data }) => setSession(data.session));
    const { data: sub } = supabase.auth.onAuthStateChange((_evt, newSession) => {
      setSession(newSession);
    });
    return () => sub.subscription.unsubscribe();
  }, []);

  const token = session?.access_token ?? null;

  useEffect(() => {
    if (!token) {
      setRuns([]);
      return;
    }
    listRuns(token)
      .then(setRuns)
      .catch((e) => setError(e.message));
  }, [token]);

  useEffect(() => {
    const url = new URL(window.location.href);
    if (activeRunId) {
      url.searchParams.set("run", activeRunId);
    } else {
      url.searchParams.delete("run");
    }
    window.history.replaceState({}, "", url.toString());
  }, [activeRunId]);

  useEffect(() => {
    if (!token || !activeRunId) {
      setActiveRun(null);
      setReport(null);
      setMessages([]);
      return;
    }

    let cancelled = false;
    let delayMs = 2000;
    let timer;

    const poll = async () => {
      try {
        const run = await getRun(token, activeRunId);
        if (cancelled) return;
        setActiveRun(run);
        setRuns((prev) =>
          prev.some((r) => r.id === run.id)
            ? prev.map((r) => (r.id === run.id ? run : r))
            : [run, ...prev]
        );

        if (run.status === "succeeded") {
          const [rep, msgs] = await Promise.all([
            getReport(token, activeRunId),
            listMessages(token, activeRunId),
          ]);
          if (!cancelled) {
            setReport(rep);
            setMessages(msgs);
          }
          return;
        }

        if (run.status === "failed") {
          return;
        }

        delayMs = Math.min(delayMs + 500, 6000);
        timer = window.setTimeout(poll, delayMs);
      } catch (e) {
        if (!cancelled) {
          setError(e.message);
          delayMs = Math.min(delayMs * 2, 12000);
          timer = window.setTimeout(poll, delayMs);
        }
      }
    };

    poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [token, activeRunId]);

  async function handleAuth(e) {
    e.preventDefault();
    if (!supabase) return;
    setAuthError(null);
    const fn =
      authMode === "signin"
        ? supabase.auth.signInWithPassword({ email: authEmail, password: authPassword })
        : supabase.auth.signUp({ email: authEmail, password: authPassword });
    const { error: err } = await fn;
    if (err) setAuthError(err.message);
  }

  async function handleSubmitTopic(e) {
    e.preventDefault();
    if (!token || !topic.trim()) return;
    setError(null);
    setSubmitting(true);
    try {
      const created = await createRun(token, topic.trim(), maxPapers);
      setRuns((prev) => [created, ...prev]);
      setActiveRunId(created.id);
      setReport(null);
      setMessages([]);
      setTopic("");
    } catch (e) {
      setError(e.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRetry(runId) {
    if (!token) return;
    setError(null);
    try {
      const updated = await retryRun(token, runId);
      setActiveRun(updated);
      setActiveRunId(runId);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleDelete(runId) {
    if (!token) return;
    setError(null);
    try {
      await deleteRun(token, runId);
      setRuns((prev) => prev.filter((r) => r.id !== runId));
      if (activeRunId === runId) {
        setActiveRunId(null);
      }
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleChat(e) {
    e.preventDefault();
    if (!token || !activeRunId || !chatInput.trim()) return;
    const question = chatInput.trim();
    setChatInput("");
    setChatLoading(true);
    setError(null);
    try {
      const tempUserMsg = {
        id: `temp-${Date.now()}`,
        run_id: activeRunId,
        role: "user",
        content: question,
        sources: [],
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, tempUserMsg]);
      const reply = await sendChatQuestion(token, activeRunId, question);
      setMessages((prev) => [...prev, reply]);
    } catch (e) {
      setError(e.message);
    } finally {
      setChatLoading(false);
    }
  }

  if (!isSupabaseConfigured) {
    return (
      <main className="main">
        <div className="card">
          <h2>Supabase Configuration Required</h2>
          <p style={{ color: "var(--muted)" }}>
            Set <code>VITE_SUPABASE_URL</code> and <code>VITE_SUPABASE_ANON_KEY</code> in{" "}
            <code>frontend/.env</code> after creating your Supabase project.
          </p>
        </div>
      </main>
    );
  }

  if (!session) {
    return (
      <main className="main" style={{ maxWidth: 440, marginTop: 80 }}>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Research Assistant</h2>
          <p style={{ color: "var(--muted)", fontSize: "0.9rem" }}>
            Sign in with your Supabase account to submit research runs and view saved reports.
          </p>
          <form onSubmit={handleAuth} style={{ display: "grid", gap: 12 }}>
            <input
              className="input"
              type="email"
              placeholder="Email"
              value={authEmail}
              onChange={(e) => setAuthEmail(e.target.value)}
              required
            />
            <input
              className="input"
              type="password"
              placeholder="Password"
              value={authPassword}
              onChange={(e) => setAuthPassword(e.target.value)}
              required
            />
            {authError && <div style={{ color: "var(--danger)", fontSize: "0.85rem" }}>{authError}</div>}
            <button className="btn" type="submit">
              {authMode === "signin" ? "Sign In" : "Create Account"}
            </button>
          </form>
          <button
            className="btn btn-secondary"
            style={{ marginTop: 12, width: "100%", justifyContent: "center" }}
            onClick={() => setAuthMode(authMode === "signin" ? "signup" : "signin")}
          >
            {authMode === "signin" ? "Need an account? Sign up" : "Already have an account? Sign in"}
          </button>
        </div>
      </main>
    );
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <strong>Research Runs</strong>
          <button
            className="btn btn-secondary"
            style={{ padding: "6px 10px" }}
            title="Sign out"
            onClick={() => supabase?.auth.signOut()}
          >
            <LogOut size={14} />
          </button>
        </div>

        <label style={{ fontSize: "0.85rem", color: "var(--muted)" }}>
          Max Papers: <strong>{maxPapers}</strong>
          <input
            type="range"
            min={3}
            max={15}
            value={maxPapers}
            onChange={(e) => setMaxPapers(Number(e.target.value))}
            style={{ width: "100%", marginTop: 6 }}
          />
        </label>

        <div style={{ overflowY: "auto", flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
          {runs.map((r) => (
            <button
              key={r.id}
              className={`run-item ${r.id === activeRunId ? "active" : ""}`}
              onClick={() => setActiveRunId(r.id)}
            >
              <div style={{ fontWeight: 600, fontSize: "0.9rem", marginBottom: 4 }}>{r.topic}</div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <StatusBadge status={r.status} />
                <span style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{r.stage}</span>
              </div>
            </button>
          ))}
        </div>
      </aside>

      <main className="main">
        <h1 style={{ marginTop: 0 }}>Multi-Agent Research Assistant</h1>

        <form onSubmit={handleSubmitTopic} className="card" style={{ display: "flex", gap: 10 }}>
          <input
            className="input"
            placeholder="Enter a research topic (e.g., retrieval-augmented generation)..."
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
          />
          <button className="btn" type="submit" disabled={submitting || !topic.trim()}>
            {submitting ? <Loader2 size={16} /> : <Search size={16} />}
            Research
          </button>
        </form>

        {error && (
          <div className="card" style={{ borderColor: "var(--danger)", color: "var(--danger)" }}>
            {error}
          </div>
        )}

        {activeRun && (
          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
              <div>
                <h2 style={{ margin: 0 }}>{activeRun.topic}</h2>
                <div style={{ marginTop: 6, display: "flex", gap: 8, alignItems: "center" }}>
                  <StatusBadge status={activeRun.status} />
                  <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                    Stage: {activeRun.stage}
                  </span>
                  <StatusBadge status={`rag:${activeRun.rag_status}`} />
                </div>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                {activeRun.status === "failed" && (
                  <button className="btn btn-secondary" onClick={() => handleRetry(activeRun.id)}>
                    <RefreshCw size={15} /> Retry
                  </button>
                )}
                {activeRun.status === "succeeded" && (
                  <button
                    className="btn btn-secondary"
                    onClick={() => downloadMarkdownReport(token, activeRun.id)}
                  >
                    <Download size={15} /> Markdown
                  </button>
                )}
                <button className="btn btn-danger" onClick={() => handleDelete(activeRun.id)}>
                  <Trash2 size={15} />
                </button>
              </div>
            </div>
            {activeRun.error_message && (
              <p style={{ color: "var(--danger)", marginBottom: 0 }}>{activeRun.error_message}</p>
            )}
          </div>
        )}

        {report && (
          <>
            {report.synthesis && (
              <section className="card">
                <h3 style={{ marginTop: 0 }}>Synthesis</h3>
                <p style={{ lineHeight: 1.65, whiteSpace: "pre-wrap" }}>{report.synthesis}</p>
              </section>
            )}

            <section>
              <h3>
                <BookOpen size={18} style={{ verticalAlign: "text-bottom", marginRight: 6 }} />
                Papers ({report.papers.length})
              </h3>
              {report.papers.map((p, idx) => (
                <PaperCard key={p.paper_id || idx} paper={p} index={idx} />
              ))}
            </section>

            <FollowUpChat
              ragStatus={report.rag_status}
              messages={messages}
              chatInput={chatInput}
              onChatInputChange={setChatInput}
              onSubmit={handleChat}
              loading={chatLoading}
            />
          </>
        )}
      </main>
    </div>
  );
}
