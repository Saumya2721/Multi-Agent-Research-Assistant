import "@testing-library/jest-dom";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import FollowUpChat from "./components/FollowUpChat.jsx";
import PaperCard from "./components/PaperCard.jsx";
import StatusBadge from "./components/StatusBadge.jsx";

describe("Frontend Components", () => {
  it("renders StatusBadge with status text", () => {
    render(<StatusBadge status="succeeded" />);
    expect(screen.getByText("succeeded")).toHaveClass("badge-ok");
  });

  it("renders PaperCard with summary, abstract-only badge, and verified quote", () => {
    const paper = {
      paper_id: "p1",
      title: "Retrieval-Augmented Generation",
      year: 2024,
      source: "arxiv",
      abstract_only: true,
      url: "https://arxiv.org/abs/1234.5678",
      summary: { tldr: "Combines retrieval with LLMs." },
      quotes: [{ quote: "Exact verbatim quote", section: "Introduction" }],
      citation_string: "Lewis et al. (2024).",
    };
    render(<PaperCard paper={paper} index={0} />);
    expect(screen.getByText(/Retrieval-Augmented Generation/)).toBeInTheDocument();
    expect(screen.getByText("Abstract Only")).toBeInTheDocument();
    expect(screen.getByText(/Exact verbatim quote/)).toBeInTheDocument();
  });

  it("disables FollowUpChat when RAG is not indexed", () => {
    render(
      <FollowUpChat
        ragStatus="skipped"
        messages={[]}
        chatInput=""
        onChatInputChange={vi.fn()}
        onSubmit={vi.fn()}
        loading={false}
      />
    );
    expect(screen.getByText(/Follow-up Q&A is unavailable/)).toBeInTheDocument();
  });
});
