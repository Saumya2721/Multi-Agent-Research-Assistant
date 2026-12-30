import "@testing-library/jest-dom";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import PaperCard from "../src/components/PaperCard.jsx";

describe("Sprint 3 PaperCard code links", () => {
  it("renders author_linked and inferred code repository badges", () => {
    render(
      <PaperCard
        index={0}
        paper={{
          paper_id: "p1",
          title: "Open RAG Framework",
          year: 2025,
          source: "arxiv",
          abstract_only: false,
          code_links: [
            {
              url: "https://github.com/org/open-rag",
              host: "github.com",
              repo: "org/open-rag",
              label: "author_linked",
              verified_reproducible: false,
            },
          ],
        }}
      />
    );
    expect(screen.getByText(/Code: org\/open-rag \(author_linked\)/)).toBeInTheDocument();
  });
});
