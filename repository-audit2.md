# Current repository audit

**Review date:** 30 December 2026  
**Baseline:** compared the working checkout with the bundled `Multi-Agent-Research-Assistant.zip` in this repository  
**Scope:** source, migrations, docs, tests, deployment files, and local required checks. No live migration or production service validation was performed.

## Executive summary

This checkout has closed several substantial issues from the earlier archive: run creation now calls an atomic Postgres run-plus-outbox function; document upload is bounded and queued for the worker; outbound PDF redirects are disabled and revalidated; proxy headers are opt-in; and Python dependencies are locked. The application test suites and production frontend build all passed locally.

I did not find a current failing test or build regression. Two important reliability gaps remain: timed-out custom MCP handlers are left running in executor threads, and hourly run quotas use a check-then-create flow that can be exceeded under concurrent requests. The backend tests also are not fully isolated from local service configuration: this run attempted a Supabase profile lookup while exercising in-memory objective notifications, then passed after the request failed. The checks are green, but the “offline” guarantee is not airtight.

## Status of the previous audit findings

| Earlier concern | Current status | Evidence |
| --- | --- | --- |
| Run and outbox were separate Supabase requests | **Fixed in current code** | `backend/services/store.py:915–938` calls `create_run_with_outbox_tx`; `supabase/migrations/20261231000003_atomic_jobs_and_settings.sql:30–99` inserts both in one function transaction. |
| MCP timeout waited on executor shutdown | **Improved, with a remaining thread leak risk** | `llm/tools/policy.py:113–125` returns without waiting, but cannot stop the running handler thread. |
| PDF upload was fully read before validation | **Fixed** | `backend/api/documents_routes.py:25–40, 72` reads in capped chunks and returns 413 early. |
| PDF analysis ran synchronously in API | **Fixed** | Upload route returns 202 and enqueues; `backend/jobs/worker.py:82–90` dispatches upload papers through the worker. |
| Uploaded source files were persisted best effort on container disk | **Fixed by removing local persistence** | `backend/api/documents_routes.py:82–94` intentionally queues extracted content only. |
| PDF redirect SSRF path | **Substantially improved** | `llm/agents/fulltext.py:182–197` disables auto redirects and validates subsequent redirect targets. DNS rebinding remains a defense-in-depth concern. |
| Forwarded IP header could be spoofed | **Fixed by default** | `backend/core/rate_limit.py:23–28` only trusts `X-Forwarded-For` when `TRUST_PROXY_HEADERS` is enabled. |
| Python dependency versions not reproducible | **Improved** | `requirements.lock` pins dependencies and CI installs it. |
| Tests not runnable in the earlier extracted workspace | **Resolved locally** | All required suites and the frontend build passed in this checkout. |

## Remaining findings

### Medium — timed-out MCP calls can leave stuck threads behind

**Evidence:** `llm/tools/policy.py:117–125` creates a new one-worker `ThreadPoolExecutor`, returns after `future.result(timeout=...)`, then calls `shutdown(wait=False)`. The comment accurately says Python cannot kill a running thread. `llm/tests/test_audit_fixes.py` releases the simulated stuck handler immediately after checking the caller returned, so it does not cover repeated never-returning handlers.

**Impact:** The request now returns promptly, fixing the earlier caller-blocking bug, but a stuck handler continues to consume a thread and its resources. Repeated timeouts can accumulate threads. Executor worker threads can also delay interpreter shutdown. MCP transport calls have their own timeout, but `ToolPolicyRegistry` accepts arbitrary handlers and cannot guarantee they honor it.

**Recommendation:** Prefer cancellable, transport-native deadlines for remote calls. For arbitrary handlers, use a bounded shared executor with admission control and a clear saturation response, or isolate calls in killable processes. Add a test that leaves handlers blocked long enough to verify thread/resource growth is bounded.

### Medium — hourly run quota can race under concurrent creation

**Evidence:** `backend/api/app.py:187–211` checks `count_recent_runs` and later creates a run. Uploads and objective scheduling have similar check-then-act paths (`backend/api/documents_routes.py:65–99`, `backend/jobs/scheduler.py:50–76`). The new atomic run/outbox RPC solves atomic persistence and idempotency, but does not reserve/check the hourly quota inside that same transaction.

**Impact:** Two concurrent requests can both observe a count below the cap and both enqueue runs. This can exceed intended per-user workload and provider spend limits, especially during bursts.

**Recommendation:** Enforce the cap transactionally in a database RPC or use a per-user advisory lock around count-and-create. Keep the same quota semantics for regular runs, document uploads, and scheduled objective runs. Add concurrency tests against Postgres or a faithful atomic in-memory implementation.

### Low to Medium — backend test suite can make real network calls based on local `.env` configuration

**Evidence:** `InMemoryKnowledgeService` defaults to `NotificationDispatcher()` (`backend/services/knowledge_service.py:125–135`). The dispatcher conditionally enables Gmail from environment settings, and the Gmail channel’s default resolver calls Supabase (`backend/services/notifications.py:40–52, 146–159`). The `test_sprint2_objectives` test constructs the in-memory service without injecting an in-memory-only dispatcher. During this audit run, objective tests logged failed Supabase profile email lookups and incurred DNS/network delay, although assertions passed.

**Impact:** Results and runtime depend on a developer’s local `.env`; tests may contact external services despite the repository’s “all tests offline” rule. A misconfigured but populated local environment can make otherwise unit-level test runs slow or expose unintended calls.

**Recommendation:** Inject an `InAppNotificationChannel`-only dispatcher in unit tests, and make in-memory services default to no external notification channels. Add a test that replaces outbound HTTP/Supabase calls with failures and asserts they are never reached. CI has clean environment variables, but that does not make local runs hermetic.

### Low — production RPC and migration behavior is not exercised against Postgres

**Evidence:** `backend/tests/test_audit_fixes.py:134–150` checks that the latest SQL migration contains expected strings. The other migration tests also inspect SQL text. The passing tests do not apply `20261231000003_atomic_jobs_and_settings.sql` to a live or disposable Postgres instance or exercise concurrent RPC calls.

**Impact:** SQL syntax, permissions, partial-index conflict inference, return-shape mismatches, and real concurrency behavior can still break deployment even when the Python tests pass. The run/outbox fix is important enough to validate at the database boundary.

**Recommendation:** Add a CI job using a disposable Supabase/Postgres-compatible database to apply all migrations from empty state and invoke `create_run_with_outbox_tx`, `retry_run_tx`, `claim_attempt_tx`, and stalled-attempt reclamation. Keep credentials test-only.

### Low — public-address checks still have DNS rebinding exposure

**Evidence:** `llm/agents/fulltext.py` validates the hostname before each request and each redirect, which closes the clear redirect bypass. The HTTP client resolves and connects separately, so the application does not bind its validation result to the actual socket address.

**Impact:** A carefully timed DNS change could theoretically resolve to a private address after validation. This is materially narrower than the previously identified redirect issue and may be acceptable for the current scholarly source model, but the check is not a complete connection-time network policy.

**Recommendation:** For stronger isolation, enforce outbound public-address policy at an egress proxy or a transport that validates the connected peer IP. Retain the unit tests for redirect blocking.

## Validation run

- Backend: **55 tests passed** (`.venv/bin/python -m unittest discover -s backend/tests -v`).
- LLM: **65 tests passed** (`.venv/bin/python -m unittest discover -s llm/tests -v`).
- Offline benchmark completed. Retrieval recall was 0.333 at k=1, 0.833 at k=3, and 1.0 at k=5. Citation judge accuracy was 1.0 on 6 examples; objective change metrics were all 1.0 on 4 examples. These are small fixtures and should not be read as production-quality estimates.
- Frontend: **30 tests passed** and `npm run build` succeeded (Vite production bundle).
- During backend tests, an objective-notification path attempted an external Supabase recipient lookup and logged a DNS failure. This is the test-isolation finding above, not a failing assertion.
- No remote Supabase migrations, production API calls, Gmail delivery, Redis deployment, or browser/device QA were performed.

## Credit where it is due

- The fix set is responsive to concrete failure modes: atomic run/outbox creation, asynchronous document handling, early size rejection, redirect-by-redirect checks, trusted-proxy opt-in, and a lockfile are all meaningful improvements.
- The repository has substantial coverage across auth/RBAC, run lifecycle, chat, memory, document upload, RAG, provider fallbacks, MCP policy, and the frontend. The added regression tests make several prior bugs less likely to return.
- The app preserves useful architectural separations and truthful reporting behaviors: source coverage, claim verification, explicit RAG status, per-user data scoping, and failed-knowledge-hooks not undoing persisted reports.
- The deployed frontend build is compact and the UI code is organized into feature pages/components rather than a single large screen file.

## UI direction and design prompt

### Product description

Build a calm, credible research workbench for people who need to move from a question to a traceable literature review. The interface should feel like a well-edited scholarly journal crossed with a modern research notebook: focused, legible, and information-dense without feeling like an enterprise admin panel. Help users understand what the system found, how complete the source evidence is, what changed over time, and what still needs their judgment.

### Prompt for a UI designer or implementation agent

> Design the Multi-Agent Research Assistant as a polished academic research workbench. Use a warm paper background, ink-dark typography, restrained forest or deep teal for primary actions, and one quiet amber accent for attention states. Pair a confident editorial serif for page titles with a highly readable sans-serif for controls and dense data. Use thin rules, compact labels, generous but disciplined spacing, and a consistent 8-point rhythm. Favor a persistent left navigation rail, a clear page title with one primary action, and a main column that can support real research content without oversized hero sections.
>
> On the dashboard, make the research question the entry point. Show active runs with meaningful progress stages, recent work with readable metadata, and an obvious upload-PDF action. Research cards should reveal status, paper count, last updated time, and evidence coverage at a glance. On a run detail page, make the synthesis easy to read while keeping citations, claims, source coverage, and contradictions inspectable nearby. Use a split layout only when it improves reading; let the report column remain wide. Chat should feel like a contextual research conversation attached to the run, not a generic chatbot landing page.
>
> Design Objectives, Findings, Updates, and Memories as parts of one coherent product. Use tables or compact rows for sortable evidence and version history; show what changed and why in plain language. Keep confidence and coverage labels literal and understated. Provide visible empty, loading, failed, and partial-evidence states, with a clear next action for each. Make destructive actions reversible where the product already supports undo. Ensure keyboard focus, contrast, responsive layouts, and reduced-motion preferences are handled deliberately.
>
> Avoid decorative gradients, glass cards, glowing blobs, gratuitous pill badges, oversized rounded containers, emoji mascots, fake charts, fake citations, and vague AI-generated copy. Do not invent data or add a “magic AI” visual metaphor. Every visual element should help the user find research, assess evidence, track change, or continue a task. Use realistic sample content only where clearly marked as demo data.

## Suggested next work

1. Bound MCP execution resources so repeated timeouts cannot leave unlimited work behind.
2. Make per-user hourly quotas atomic across runs, uploads, and scheduled work.
3. Make backend unit tests independent of all `.env` notification and database settings.
4. Validate all migrations and critical RPCs against disposable Postgres in CI.
5. Keep connection-time outbound network enforcement as a future hardening item.
