import "@testing-library/jest-dom";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import FollowUpChat from "../src/components/FollowUpChat.jsx";
import PaperCard from "../src/components/PaperCard.jsx";
import StatusBadge from "../src/components/StatusBadge.jsx";

describe("Frontend Components", () => {
  it("renders StatusBadge with status text", () => {
    render(<StatusBadge status="succeeded" />);
    expect(screen.getByText("succeeded")).toHaveClass("badge-ok");
  });

  it("renders neutral and error styles for skipped and contradicted statuses", () => {
    const { rerender } = render(<StatusBadge status="rag:skipped" />);
    expect(screen.getByText("rag:skipped")).toHaveClass("badge");
    expect(screen.getByText("rag:skipped")).not.toHaveClass("badge-warn");
    rerender(<StatusBadge status="contradicted" />);
    expect(screen.getByText("contradicted")).toHaveClass("badge-err");
    rerender(<StatusBadge status="supported" />);
    expect(screen.getByText("supported")).toHaveClass("badge-ok");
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

  it("renders PaperCard with partial full text coverage and verified claims", () => {
    const paper = {
      paper_id: "p2",
      title: "Claim Verified Study",
      year: 2025,
      source: "arxiv",
      abstract_only: false,
      source_coverage: { status: "partial_full_text", truncated: true, chars_analyzed: 3500, chars_extracted: 12000 },
      claims: [
        {
          claim_id: "cl_1",
          claim_text: "RAG reduces hallucinations on open-domain QA.",
          verification_status: "supported",
          support_relation: "supports",
          scope: "full_text",
          rationale: "Directly stated in Results.",
        },
      ],
    };
    render(<PaperCard paper={paper} index={0} />);
    expect(screen.getByText("Partial Full Text")).toBeInTheDocument();
    expect(screen.getByText(/3500\/12000 chars/)).toBeInTheDocument();
    expect(screen.getByText("Verified Claims (1)")).toBeInTheDocument();
    expect(screen.getByText(/RAG reduces hallucinations/)).toBeInTheDocument();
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
