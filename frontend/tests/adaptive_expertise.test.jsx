import "@testing-library/jest-dom";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DashboardPage from "../src/pages/DashboardPage.jsx";
import RunDetailPage from "../src/pages/RunDetailPage.jsx";

const apiMocks = vi.hoisted(() => ({
  analyzeTopic: vi.fn(),
  suggestSubtopics: vi.fn(),
  simplifyReport: vi.fn(),
}));

vi.mock("../src/lib/api.js", () => apiMocks);

describe("Adaptive Expertise UX", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("opens refinement card, auto-generates subtopics, and runs chosen subtopic + level", async () => {
    apiMocks.analyzeTopic.mockResolvedValue({
      topic: "transformers",
      is_broad: true,
      reason: "Broad umbrella topic.",
      provider: "jev",
    });
    apiMocks.suggestSubtopics.mockResolvedValue({
      topic: "transformers",
      expertise_level: "beginner",
      subtopics: [
        { title: "Self-attention intuition for beginners", why: "Core mental model." },
      ],
      provider: "groq",
    });

    const onCreateRun = vi.fn().mockResolvedValue(undefined);
    render(
      <DashboardPage
        runs={[]}
        loading={false}
        error={null}
        maxPapersLimit={4}
        onCreateRun={onCreateRun}
        onOpenRun={vi.fn()}
        onTogglePin={vi.fn()}
        onToggleArchive={vi.fn()}
        onDownload={vi.fn()}
        onRetry={vi.fn()}
        onDelete={vi.fn()}
        onFilterChange={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Beginner" }));
    fireEvent.change(screen.getByPlaceholderText(/Start new research/), {
      target: { value: "transformers" },
    });
    fireEvent.click(screen.getByRole("button", { name: /New Research/i }));

    expect(await screen.findByText(/Self-attention intuition for beginners/)).toBeInTheDocument();
    expect(apiMocks.suggestSubtopics).toHaveBeenCalledWith("transformers", "beginner", 5);

    fireEvent.click(screen.getByText("Self-attention intuition for beginners"));
    fireEvent.click(screen.getByRole("button", { name: /Start Research/i }));
    await waitFor(() => {
      expect(onCreateRun).toHaveBeenCalledWith(
        "Self-attention intuition for beginners",
        4,
        { expertise_level: "beginner", direction: undefined }
      );
    });
  });

  it("toggles Simplify view and submits Custom Re-run with direction and level", async () => {
    apiMocks.simplifyReport.mockResolvedValue({
      plain_summary: "AI reads long text faster by skipping irrelevant words.",
      analogies: ["Like skimming headings first."],
      glossary: [{ term: "Attention", definition: "Focusing on key words." }],
      start_here: ["Paper One"],
      provider: "groq",
    });

    const onRerun = vi.fn();
    render(
      <RunDetailPage
        run={{
          id: "run-1",
          topic: "Sparse Attention",
          status: "succeeded",
          stage: "complete",
          rag_status: "indexed",
          paper_count: 4,
          options: { expertise_level: "advanced", direction: "kernel speed" },
        }}
        report={{
          synthesis: "Dense technical overview.",
          rag_status: "indexed",
          structured_synthesis: {},
          papers: [],
        }}
        messages={[]}
        chatInput=""
        chatLoading={false}
        error={null}
        onBack={vi.fn()}
        onChatInputChange={vi.fn()}
        onChatSubmit={vi.fn()}
        onRetry={vi.fn()}
        onRerun={onRerun}
        onDownload={vi.fn()}
        onTogglePin={vi.fn()}
        onToggleArchive={vi.fn()}
        onDelete={vi.fn()}
      />
    );

    // Simplify toggle
    fireEvent.click(screen.getByRole("button", { name: /Simplify/i }));
    expect(await screen.findByText(/AI reads long text faster/)).toBeInTheDocument();
    expect(screen.getByText("Focusing on key words.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show Original/i }));
    expect(screen.getByText("Dense technical overview.")).toBeInTheDocument();

    // Custom Re-run form
    fireEvent.click(screen.getByRole("button", { name: /Custom Re-run/i }));
    fireEvent.change(screen.getByLabelText("Re-run direction"), {
      target: { value: "memory trade-offs on edge devices" },
    });
    fireEvent.click(screen.getByRole("button", { name: "beginner" }));
    fireEvent.click(screen.getByRole("button", { name: /Start Re-run/i }));
    expect(onRerun).toHaveBeenCalledWith("run-1", {
      topic: "Sparse Attention",
      direction: "memory trade-offs on edge devices",
      expertise_level: "beginner",
    });
  });
});
