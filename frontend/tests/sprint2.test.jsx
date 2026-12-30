import "@testing-library/jest-dom";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FindingsPage from "../src/pages/FindingsPage.jsx";
import ObjectivesPage from "../src/pages/ObjectivesPage.jsx";
import UpdatesPage from "../src/pages/UpdatesPage.jsx";

const apiMocks = vi.hoisted(() => ({
  listObjectives: vi.fn(),
  createObjective: vi.fn(),
  pauseObjective: vi.fn(),
  resumeObjective: vi.fn(),
  archiveObjective: vi.fn(),
  runObjectiveNow: vi.fn(),
  listFindings: vi.fn(),
  searchFindings: vi.fn(),
  getFindingVersions: vi.fn(),
  revokeFinding: vi.fn(),
  listUpdates: vi.fn(),
  markUpdateRead: vi.fn(),
  markAllUpdatesRead: vi.fn(),
}));

vi.mock("../src/lib/api.js", () => apiMocks);

describe("Sprint 2 Pages", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("ObjectivesPage creates, pauses, and triggers Run Now", async () => {
    apiMocks.listObjectives.mockResolvedValue([
      {
        id: "o1",
        title: "RAG Watch",
        question: "Hybrid RAG evals",
        status: "active",
        health: "healthy",
        cadence: "weekly",
        version: 1,
        next_run_at: "2027-01-05T00:00:00Z",
      },
    ]);
    apiMocks.pauseObjective.mockResolvedValue({
      id: "o1",
      title: "RAG Watch",
      question: "Hybrid RAG evals",
      status: "paused",
      health: "paused",
      cadence: "weekly",
      version: 1,
    });
    apiMocks.runObjectiveNow.mockResolvedValue({ id: "run-99" });

    const onOpenRun = vi.fn();
    render(<ObjectivesPage onOpenRun={onOpenRun} />);
    expect(await screen.findByText("RAG Watch")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Run Now"));
    await waitFor(() => expect(onOpenRun).toHaveBeenCalledWith("run-99"));

    fireEvent.click(screen.getByLabelText("Pause RAG Watch"));
    await waitFor(() => expect(apiMocks.pauseObjective).toHaveBeenCalledWith(null, "o1"));
  });

  it("FindingsPage renders provenance, expands version history, and revokes", async () => {
    apiMocks.listFindings.mockResolvedValue([
      {
        id: "f1",
        statement: "RAG reduces clinical hallucination rates.",
        status: "superseded",
        verification_status: "supported",
        scope: "full_text",
        current_version: 2,
        confidence: 0.92,
        provenance: { paper_title: "Clinical RAG", doi: "10.1000/bio.1" },
      },
    ]);
    apiMocks.getFindingVersions.mockResolvedValue([
      { id: "v1", version: 1, status: "active", verification_status: "supported", confidence: 0.8 },
      { id: "v2", version: 2, status: "superseded", verification_status: "supported", confidence: 0.92, change_reason: "full_text upgrade" },
    ]);
    apiMocks.revokeFinding.mockResolvedValue({ id: "f1", status: "revoked" });

    render(<FindingsPage />);
    expect(await screen.findByText("RAG reduces clinical hallucination rates.")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("View version history"));
    expect(await screen.findByText(/full_text upgrade/)).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Revoke finding"));
    await waitFor(() => expect(apiMocks.revokeFinding).toHaveBeenCalledWith(null, "f1"));
  });

  it("UpdatesPage displays updates and supports mark read & mark all read", async () => {
    apiMocks.listUpdates.mockResolvedValue([
      {
        id: "u1",
        objective_id: "o1",
        run_id: "run-1",
        summary: "Update detected: 2 new paper(s).",
        material_change: true,
        should_notify: true,
        new_papers: [{ title: "Paper A" }, { title: "Paper B" }],
        disagreements: [],
        read_at: null,
        created_at: "2026-12-29T12:00:00Z",
      },
    ]);
    apiMocks.markUpdateRead.mockResolvedValue({
      id: "u1",
      objective_id: "o1",
      run_id: "run-1",
      summary: "Update detected: 2 new paper(s).",
      material_change: true,
      should_notify: true,
      read_at: "2026-12-29T12:05:00Z",
      created_at: "2026-12-29T12:00:00Z",
    });
    apiMocks.markAllUpdatesRead.mockResolvedValue({ marked_read: 1 });

    const onOpenRun = vi.fn();
    const onUnreadCountChange = vi.fn();
    render(<UpdatesPage onOpenRun={onOpenRun} onUnreadCountChange={onUnreadCountChange} />);

    expect(await screen.findByText("Update detected: 2 new paper(s).")).toBeInTheDocument();
    fireEvent.click(screen.getByText("View Run"));
    expect(onOpenRun).toHaveBeenCalledWith("run-1");

    fireEvent.click(screen.getByText("Mark Read"));
    await waitFor(() => expect(apiMocks.markUpdateRead).toHaveBeenCalledWith(null, "u1"));
    expect(onUnreadCountChange).toHaveBeenCalledWith(0);
  });
});
