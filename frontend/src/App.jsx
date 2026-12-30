import { useCallback, useEffect, useRef, useState } from "react";
import { Bell, Brain, LayoutDashboard, Library, Loader2, LogOut, Radar, Search } from "lucide-react";
import AuthPage from "./components/AuthPage.jsx";
import CommandPalette from "./components/CommandPalette.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import FindingsPage from "./pages/FindingsPage.jsx";
import MemoriesPage from "./pages/MemoriesPage.jsx";
import OAuthCallbackPage from "./pages/OAuthCallbackPage.jsx";
import ObjectivesPage from "./pages/ObjectivesPage.jsx";
import ResetPasswordPage from "./pages/ResetPasswordPage.jsx";
import RunDetailPage from "./pages/RunDetailPage.jsx";
import UpdatesPage from "./pages/UpdatesPage.jsx";
import {
  createRun,
  createThread,
  deleteRun,
  deleteThread,
  downloadMarkdownReport,
  editAndRegenerateMessage,
  exchangeCode,
  exchangeSession,
  getConfigLimits,
  getMe,
  getReport,
  getRun,
  getThreadMemory,
  listRuns,
  listThreadMessages,
  listThreads,
  renameThread,
  rerunResearch,
  restoreThread,
  retryRun,
  sendThreadChatQuestion,
  signOut,
  undoLastTurn,
  updateAdminSettings,
  updateRun,
} from "./lib/api.js";

export default function App() {
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [isResetRoute, setIsResetRoute] = useState(
    () => window.location.pathname === "/auth/reset-password"
  );
  const [isOAuthCallback, setIsOAuthCallback] = useState(() => {
    if (window.location.pathname !== "/auth/callback") return false;
    const sp = new URLSearchParams(window.location.search);
    return sp.has("code") || sp.has("error");
  });
  const authInitRan = useRef(false);
  const mountedRef = useRef(true);

  const [runs, setRuns] = useState([]);
  const [runsLoading, setRunsLoading] = useState(false);
  const [activeFilters, setActiveFilters] = useState({ archived: "false" });
  const [view, setView] = useState("dashboard"); // "dashboard" | "objectives" | "findings" | "updates" | "memories"
  const [returnView, setReturnView] = useState("dashboard");
  const [maxPapersLimit, setMaxPapersLimit] = useState(4);
  const [manimRenderEnabled, setManimRenderEnabled] = useState(false);
  const [unreadUpdates, setUnreadUpdates] = useState(0);
  const [activeRunId, setActiveRunId] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("run");
  });
  const [activeRun, setActiveRun] = useState(null);
  const [report, setReport] = useState(null);
  const [threads, setThreads] = useState([]);
  const [activeThreadId, setActiveThreadId] = useState(null);
  const [threadMemory, setThreadMemory] = useState(null);
  const [deletedThreadToast, setDeletedThreadToast] = useState(null);
  const undoToastTimerRef = useRef(null);
  const [messages, setMessages] = useState([]);

  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [error, setError] = useState(null);

  // Global Cmd/Ctrl+K command palette shortcut
  useEffect(() => {
    if (!user) return;
    function onKeyDown(e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((v) => !v);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [user]);

  // Bootstrap cookie session (supports implicit #access_token and PKCE ?code= callbacks)
  useEffect(() => {
    mountedRef.current = true;
    if (isResetRoute || isOAuthCallback) {
      setAuthChecking(false);
      return () => {
        mountedRef.current = false;
      };
    }
    if (authInitRan.current) {
      return () => {
        mountedRef.current = false;
      };
    }
    authInitRan.current = true;

    const initAuth = async () => {
      try {
        const hash = window.location.hash.startsWith("#") ? window.location.hash.slice(1) : "";
        const hashParams = new URLSearchParams(hash);
        const searchParams = new URLSearchParams(window.location.search);
        const accessToken = hashParams.get("access_token");
        const refreshToken = hashParams.get("refresh_token");
        const pkceCode = searchParams.get("code");

        if (accessToken) {
          const res = await exchangeSession(accessToken, refreshToken);
          const nextPath = window.location.pathname === "/auth/callback" ? "/" : window.location.pathname + window.location.search;
          window.history.replaceState({}, "", nextPath);
          if (mountedRef.current && res.user) setUser(res.user);
          return;
        }

        if (pkceCode) {
          const res = await exchangeCode(pkceCode);
          searchParams.delete("code");
          const cleanQuery = searchParams.toString();
          const nextPath = window.location.pathname === "/auth/callback" ? "/" : window.location.pathname;
          window.history.replaceState({}, "", nextPath + (cleanQuery ? `?${cleanQuery}` : ""));
          if (mountedRef.current && res.user) setUser(res.user);
          return;
        }

        const profile = await getMe();
        if (mountedRef.current) setUser(profile);
      } catch {
        if (mountedRef.current) setUser(null);
      } finally {
        if (mountedRef.current) setAuthChecking(false);
      }
    };
    initAuth();
    return () => {
      mountedRef.current = false;
    };
  }, [isResetRoute, isOAuthCallback]);

  const isAuthenticated = Boolean(user);
  const token = null; // HttpOnly cookie auth (credentials: "include")

  const fetchRuns = useCallback(
    async (filters) => {
      if (!isAuthenticated) return;
      setRunsLoading(true);
      setError(null);
      try {
        const data = await listRuns(token, filters);
        setRuns(data);
      } catch (e) {
        setError(e.message);
      } finally {
        setRunsLoading(false);
      }
    },
    [isAuthenticated]
  );

  useEffect(() => {
    if (!isAuthenticated) {
      setRuns([]);
      return;
    }
    fetchRuns(activeFilters);
  }, [isAuthenticated, activeFilters, fetchRuns]);

  useEffect(() => {
    if (!isAuthenticated) return;
    getConfigLimits()
      .then((cfg) => {
        if (cfg?.default_max_papers) setMaxPapersLimit(Number(cfg.default_max_papers));
        if (typeof cfg?.manim_render_enabled === "boolean") {
          setManimRenderEnabled(cfg.manim_render_enabled);
        }
      })
      .catch(() => {
        // Keep safe default (4)
      });
  }, [isAuthenticated]);

  // Keep Dashboard card statuses live while any run is queued/running
  useEffect(() => {
    if (!isAuthenticated || activeRunId || view !== "dashboard") return;
    const hasActive = runs.some((r) => r.status === "queued" || r.status === "running");
    if (!hasActive) return;
    const timer = window.setInterval(() => {
      fetchRuns(activeFilters);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [isAuthenticated, activeRunId, view, runs, activeFilters, fetchRuns]);

  useEffect(() => {
    const url = new URL(window.location.href);
    if (activeRunId) {
      url.searchParams.set("run", activeRunId);
    } else {
      url.searchParams.delete("run");
    }
    window.history.replaceState({}, "", url.toString());
  }, [activeRunId]);

  const loadThreadData = useCallback(
    async (runId, threadId) => {
      if (!runId || !threadId) {
        setMessages([]);
        setThreadMemory(null);
        return;
      }
      const [msgs, mem] = await Promise.all([
        listThreadMessages(token, runId, threadId),
        getThreadMemory(token, runId, threadId).catch(() => null),
      ]);
      setMessages(msgs);
      setThreadMemory(mem);
    },
    []
  );

  useEffect(() => {
    if (!isAuthenticated || !activeRunId) {
      setActiveRun(null);
      setReport(null);
      setThreads([]);
      setActiveThreadId(null);
      setThreadMemory(null);
      setDeletedThreadToast(null);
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
          const [rep, threadList] = await Promise.all([
            getReport(token, activeRunId),
            listThreads(token, activeRunId),
          ]);
          if (cancelled) return;
          setReport(rep);
          setThreads(threadList);
          const nextTid = threadList[0]?.id || null;
          setActiveThreadId(nextTid);
          if (nextTid) {
            const [msgs, mem] = await Promise.all([
              listThreadMessages(token, activeRunId, nextTid),
              getThreadMemory(token, activeRunId, nextTid).catch(() => null),
            ]);
            if (!cancelled) {
              setMessages(msgs);
              setThreadMemory(mem);
            }
          } else {
            setMessages([]);
            setThreadMemory(null);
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
  }, [isAuthenticated, activeRunId]);

  useEffect(() => {
    return () => {
      if (undoToastTimerRef.current) {
        window.clearTimeout(undoToastTimerRef.current);
      }
    };
  }, []);

  async function handleSignOut() {
    try {
      await signOut();
    } catch {
      // clear client state regardless
    }
    setUser(null);
    setRuns([]);
    setActiveRunId(null);
    setActiveRun(null);
    setReport(null);
    setMessages([]);
  }

  async function handleCreateRun(topic, maxPapers, extra = {}) {
    setError(null);
    try {
      const created = await createRun(token, topic, user?.role === "admin" ? maxPapers : null, extra);
      setRuns((prev) => [created, ...prev]);
      setReturnView("dashboard");
      setActiveRunId(created.id);
      setReport(null);
      setMessages([]);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleUpdateMaxPapersLimit(nextVal) {
    setError(null);
    try {
      const updated = await updateAdminSettings({
        default_max_papers: Number(nextVal),
        max_papers_limit: Number(nextVal),
      });
      setMaxPapersLimit(Number(updated.default_max_papers));
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleTogglePin(run) {
    setError(null);
    try {
      const updated = await updateRun(token, run.id, { is_pinned: !run.is_pinned });
      setRuns((prev) =>
        prev
          .map((r) => (r.id === run.id ? updated : r))
          .sort((a, b) => Number(Boolean(b.is_pinned)) - Number(Boolean(a.is_pinned)))
      );
      if (activeRun?.id === run.id) setActiveRun(updated);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleToggleArchive(run) {
    setError(null);
    try {
      const updated = await updateRun(token, run.id, { is_archived: !run.is_archived });
      if (activeRun?.id === run.id) setActiveRun(updated);
      fetchRuns(activeFilters);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleRetry(runId) {
    setError(null);
    try {
      const updated = await retryRun(token, runId);
      setActiveRun(updated);
      setActiveRunId(runId);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleRerun(runId, options = {}) {
    setError(null);
    try {
      const created = await rerunResearch(token, runId, options);
      setRuns((prev) => [created, ...prev]);
      setActiveRunId(created.id);
      setReport(null);
      setMessages([]);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleDelete(runId) {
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

  async function submitQuestion(questionText) {
    if (!isAuthenticated || !activeRunId || !questionText.trim()) return;
    const question = questionText.trim();
    setChatInput("");
    setChatLoading(true);
    setError(null);
    try {
      let tid = activeThreadId;
      if (!tid) {
        const created = await createThread(token, activeRunId, "General");
        setThreads((prev) => [created, ...prev]);
        setActiveThreadId(created.id);
        tid = created.id;
      }
      const tempUserMsg = {
        id: `temp-${Date.now()}`,
        run_id: activeRunId,
        thread_id: tid,
        role: "user",
        content: question,
        sources: [],
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, tempUserMsg]);
      await sendThreadChatQuestion(token, activeRunId, tid, question);
      const [updatedThreads] = await Promise.all([
        listThreads(token, activeRunId),
        loadThreadData(activeRunId, tid),
      ]);
      setThreads(updatedThreads);
    } catch (e) {
      setError(e.message);
    } finally {
      setChatLoading(false);
    }
  }

  async function handleChat(e) {
    e.preventDefault();
    await submitQuestion(chatInput);
  }

  async function handleSelectThread(threadId) {
    if (!activeRunId || threadId === activeThreadId) return;
    setActiveThreadId(threadId);
    setError(null);
    try {
      await loadThreadData(activeRunId, threadId);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleCreateThread() {
    if (!activeRunId) return;
    setError(null);
    try {
      const created = await createThread(token, activeRunId, "New Chat");
      setThreads((prev) => [created, ...prev]);
      setActiveThreadId(created.id);
      setMessages([]);
      setThreadMemory({
        thread_id: created.id,
        run_id: activeRunId,
        message_count: 0,
        estimated_tokens: 0,
        max_total_tokens: 6000,
        has_summary: false,
        summary: "",
      });
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleRenameThread(threadId, title) {
    if (!activeRunId) return;
    setError(null);
    try {
      const updated = await renameThread(token, activeRunId, threadId, title);
      setThreads((prev) => prev.map((t) => (t.id === threadId ? updated : t)));
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleDeleteThread(thread) {
    if (!activeRunId) return;
    setError(null);
    try {
      await deleteThread(token, activeRunId, thread.id, false);
      const remaining = threads.filter((t) => t.id !== thread.id);
      setThreads(remaining);
      setDeletedThreadToast(thread);
      if (undoToastTimerRef.current) window.clearTimeout(undoToastTimerRef.current);
      undoToastTimerRef.current = window.setTimeout(() => {
        setDeletedThreadToast(null);
      }, 5000);

      if (activeThreadId === thread.id) {
        if (remaining.length > 0) {
          setActiveThreadId(remaining[0].id);
          await loadThreadData(activeRunId, remaining[0].id);
        } else {
          const fresh = await listThreads(token, activeRunId);
          setThreads(fresh);
          const nextId = fresh[0]?.id || null;
          setActiveThreadId(nextId);
          await loadThreadData(activeRunId, nextId);
        }
      }
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleUndoDeleteThread() {
    if (!activeRunId || !deletedThreadToast) return;
    setError(null);
    if (undoToastTimerRef.current) window.clearTimeout(undoToastTimerRef.current);
    const toRestore = deletedThreadToast;
    setDeletedThreadToast(null);
    try {
      const restored = await restoreThread(token, activeRunId, toRestore.id);
      const updatedList = await listThreads(token, activeRunId);
      setThreads(updatedList);
      setActiveThreadId(restored.id);
      await loadThreadData(activeRunId, restored.id);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleUndoLastTurn() {
    if (!activeRunId || !activeThreadId) return;
    setError(null);
    setChatLoading(true);
    try {
      const res = await undoLastTurn(token, activeRunId, activeThreadId);
      if (res.restored_prompt) {
        setChatInput(res.restored_prompt);
      }
      await loadThreadData(activeRunId, activeThreadId);
    } catch (e) {
      setError(e.message);
    } finally {
      setChatLoading(false);
    }
  }

  async function handleEditMessage(messageId, newContent) {
    if (!activeRunId || !activeThreadId) return;
    setError(null);
    setChatLoading(true);
    try {
      await editAndRegenerateMessage(token, activeRunId, activeThreadId, messageId, newContent);
      await loadThreadData(activeRunId, activeThreadId);
    } catch (e) {
      setError(e.message);
    } finally {
      setChatLoading(false);
    }
  }

  const handleFilterChange = useCallback((nextFilters) => {
    setActiveFilters((prev) =>
      prev.q === nextFilters.q &&
      prev.status === nextFilters.status &&
      prev.archived === nextFilters.archived
        ? prev
        : nextFilters
    );
  }, []);

  if (isOAuthCallback) {
    return (
      <OAuthCallbackPage
        onAuthenticated={(profile) => {
          setIsOAuthCallback(false);
          setUser(profile);
        }}
        onBackToSignIn={() => {
          window.history.replaceState({}, "", "/");
          setIsOAuthCallback(false);
          setUser(null);
        }}
      />
    );
  }

  if (isResetRoute) {
    return (
      <ResetPasswordPage
        onComplete={() => {
          window.history.replaceState({}, "", "/");
          setIsResetRoute(false);
          setUser(null);
        }}
      />
    );
  }

  if (authChecking) {
    return (
      <main className="main" style={{ maxWidth: 420, marginTop: 96 }}>
        <div className="card" style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Loader2 size={18} className="spin-icon" style={{ color: "var(--accent)" }} />
          <span>Checking session...</span>
        </div>
      </main>
    );
  }

  if (!user) {
    return <AuthPage onAuthenticated={(profile) => setUser(profile)} />;
  }

  return (
    <div className="app-shell">
      <aside className="nav-rail" aria-label="Primary navigation">
        <div className="nav-rail-top">
          <button
            type="button"
            className="nav-brand"
            onClick={() => {
              setActiveRunId(null);
              setView("dashboard");
            }}
          >
            <span className="nav-brand-eyebrow">Academic Workbench</span>
            Research Assistant
          </button>

          <button
            type="button"
            className="cmd-trigger"
            onClick={() => setCmdOpen(true)}
            aria-label="Open command palette"
          >
            <Search size={13} aria-hidden="true" />
            <span>Quick jump...</span>
            <kbd className="kbd-chip">⌘K</kbd>
          </button>

          <nav className="nav-links">
            <button
              type="button"
              className={`nav-item ${view === "dashboard" && !activeRunId ? "active" : ""}`}
              onClick={() => {
                setActiveRunId(null);
                setView("dashboard");
              }}
            >
              <LayoutDashboard size={15} /> Dashboard
            </button>
            <button
              type="button"
              className={`nav-item ${view === "objectives" && !activeRunId ? "active" : ""}`}
              onClick={() => {
                setActiveRunId(null);
                setView("objectives");
              }}
            >
              <Radar size={15} /> Objectives
            </button>
            <button
              type="button"
              className={`nav-item ${view === "findings" && !activeRunId ? "active" : ""}`}
              onClick={() => {
                setActiveRunId(null);
                setView("findings");
              }}
            >
              <Library size={15} /> Findings
            </button>
            <button
              type="button"
              className={`nav-item ${view === "updates" && !activeRunId ? "active" : ""}`}
              onClick={() => {
                setActiveRunId(null);
                setView("updates");
              }}
            >
              <Bell size={15} /> Updates
              {unreadUpdates > 0 && <span className="nav-count">{unreadUpdates}</span>}
            </button>
            <button
              type="button"
              className={`nav-item ${view === "memories" && !activeRunId ? "active" : ""}`}
              onClick={() => {
                setActiveRunId(null);
                setView("memories");
              }}
            >
              <Brain size={15} /> Memories
            </button>
          </nav>
        </div>

        <div className="nav-account">
          <div className="nav-account-meta">
            <strong>@{user.username}</strong>
            <span>{user.email}</span>
          </div>
          <button
            className="icon-btn"
            title="Sign out"
            aria-label="Sign out"
            onClick={handleSignOut}
          >
            <LogOut size={14} />
          </button>
        </div>
      </aside>

      <div className="app-content">
        {activeRunId ? (
        <RunDetailPage
          run={activeRun}
          report={report}
          threads={threads}
          activeThreadId={activeThreadId}
          threadMemory={threadMemory}
          deletedThreadToast={deletedThreadToast}
          messages={messages}
          chatInput={chatInput}
          chatLoading={chatLoading}
          error={error}
          backLabel={
            returnView === "objectives"
              ? "Objectives"
              : returnView === "updates"
              ? "Updates"
              : "Dashboard"
          }
          manimRenderEnabled={manimRenderEnabled}
          onBack={() => {
            setActiveRunId(null);
            setView(returnView);
          }}
          onChatInputChange={setChatInput}
          onChatSubmit={handleChat}
          onSelectThread={handleSelectThread}
          onCreateThread={handleCreateThread}
          onRenameThread={handleRenameThread}
          onDeleteThread={handleDeleteThread}
          onUndoDeleteThread={handleUndoDeleteThread}
          onUndoLastTurn={handleUndoLastTurn}
          onEditMessage={handleEditMessage}
          onQuickChip={(chip) => submitQuestion(chip)}
          onRetry={handleRetry}
          onRerun={handleRerun}
          onDownload={(id) => downloadMarkdownReport(token, id)}
          onTogglePin={handleTogglePin}
          onToggleArchive={handleToggleArchive}
          onDelete={handleDelete}
        />
      ) : view === "objectives" ? (
        <ObjectivesPage
          maxPapersLimit={maxPapersLimit}
          isAdmin={user?.role === "admin"}
          onOpenRun={(id) => {
            setReturnView("objectives");
            setActiveRunId(id);
          }}
        />
      ) : view === "findings" ? (
        <FindingsPage />
      ) : view === "updates" ? (
        <UpdatesPage
          onOpenRun={(id) => {
            setReturnView("updates");
            setActiveRunId(id);
          }}
          onUnreadCountChange={setUnreadUpdates}
        />
      ) : view === "memories" ? (
        <MemoriesPage user={user} onBack={() => setView("dashboard")} />
      ) : (
        <DashboardPage
          runs={runs}
          loading={runsLoading}
          error={error}
          maxPapersLimit={maxPapersLimit}
          isAdmin={user?.role === "admin"}
          onUpdateMaxPapersLimit={handleUpdateMaxPapersLimit}
          onCreateRun={handleCreateRun}
          onOpenRun={(id) => {
            setReturnView("dashboard");
            setActiveRunId(id);
          }}
          onTogglePin={handleTogglePin}
          onToggleArchive={handleToggleArchive}
          onDownload={(id) => downloadMarkdownReport(token, id)}
          onRetry={handleRetry}
          onDelete={handleDelete}
          onFilterChange={handleFilterChange}
        />
        )}
      </div>
      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        runs={runs}
        onNavigate={(nextView) => {
          setActiveRunId(null);
          setView(nextView);
        }}
        onOpenRun={(id) => {
          setReturnView(view === "objectives" || view === "updates" ? view : "dashboard");
          setActiveRunId(id);
        }}
      />
    </div>
  );
}
