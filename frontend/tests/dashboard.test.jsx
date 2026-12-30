import "@testing-library/jest-dom";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ResearchCard from "../src/components/ResearchCard.jsx";
import DashboardPage from "../src/pages/DashboardPage.jsx";
import RunDetailPage from "../src/pages/RunDetailPage.jsx";

describe("Dashboard Cards & RunDetailPage", () => {
  const sampleRun = {
    id: "run-1",
    topic: "Retrieval-Augmented Generation",
    status: "succeeded",
    stage: "complete",
    rag_status: "indexed",
    paper_count: 6,
    is_pinned: true,
    is_archived: false,
    tags: ["RAG", "Thesis"],
    created_at: "2026-12-29T10:00:00Z",
  };

  it("renders ResearchCard with badges, tags, and fires quick actions", () => {
    const onOpen = vi.fn();
    const onTogglePin = vi.fn();
    const onToggleArchive = vi.fn();
    render(
      <ResearchCard
        run={sampleRun}
        onOpen={onOpen}
        onTogglePin={onTogglePin}
        onToggleArchive={onToggleArchive}
        onDownload={vi.fn()}
        onRetry={vi.fn()}
        onDelete={vi.fn()}
      />
    );
    expect(screen.getByText("Retrieval-Augmented Generation")).toBeInTheDocument();
    expect(screen.getByText("6 papers")).toBeInTheDocument();
    expect(screen.getByText("#RAG")).toBeInTheDocument();

    fireEvent.click(screen.getByText("6 papers"));
    expect(onOpen).toHaveBeenCalledWith("run-1");
    fireEvent.click(screen.getByTitle("Unpin"));
    expect(onTogglePin).toHaveBeenCalledWith(sampleRun);
    fireEvent.click(screen.getByTitle("Archive"));
    expect(onToggleArchive).toHaveBeenCalledWith(sampleRun);
  });

  it("renders DashboardPage card grid and empty state", () => {
    const { rerender } = render(
      <DashboardPage
        runs={[sampleRun]}
        loading={false}
        error={null}
        onCreateRun={vi.fn()}
        onOpenRun={vi.fn()}
        onTogglePin={vi.fn()}
        onToggleArchive={vi.fn()}
        onDownload={vi.fn()}
        onRetry={vi.fn()}
        onDelete={vi.fn()}
        onFilterChange={vi.fn()}
      />
    );
    expect(screen.getByText("Research Dashboard")).toBeInTheDocument();
    expect(screen.getByText("Retrieval-Augmented Generation")).toBeInTheDocument();

    rerender(
      <DashboardPage
        runs={[]}
        loading={false}
        error={null}
        onCreateRun={vi.fn()}
        onOpenRun={vi.fn()}
        onTogglePin={vi.fn()}
        onToggleArchive={vi.fn()}
        onDownload={vi.fn()}
        onRetry={vi.fn()}
        onDelete={vi.fn()}
        onFilterChange={vi.fn()}
      />
    );
    expect(screen.getByText(/No research runs yet/i)).toBeInTheDocument();
  });

  it("renders RunDetailPage with back button and switches tabs", () => {
    const onBack = vi.fn();
    render(
      <RunDetailPage
        run={sampleRun}
        report={{
          synthesis: "Overall synthesis text.",
          rag_status: "indexed",
          papers: [{ paper_id: "p1", title: "RAG Paper", year: 2024, source: "arxiv", abstract_only: false }],
        }}
        messages={[]}
        chatInput=""
        chatLoading={false}
        error={null}
        onBack={onBack}
        onChatInputChange={vi.fn()}
        onChatSubmit={vi.fn()}
        onRetry={vi.fn()}
        onRerun={vi.fn()}
        onDownload={vi.fn()}
        onTogglePin={vi.fn()}
        onToggleArchive={vi.fn()}
        onDelete={vi.fn()}
      />
    );
    expect(screen.getByText("Overall synthesis text.")).toBeInTheDocument();
    fireEvent.click(screen.getByText(/Papers & Claims/));
    expect(screen.getByText(/RAG Paper/)).toBeInTheDocument();
    fireEvent.click(screen.getByText(/Back to Dashboard/));
    expect(onBack).toHaveBeenCalledTimes(1);
  });
});
