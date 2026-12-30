import "@testing-library/jest-dom";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import CommandPalette from "../src/components/CommandPalette.jsx";
import EvidenceSummaryBar from "../src/components/EvidenceSummaryBar.jsx";
import PipelineStepper from "../src/components/PipelineStepper.jsx";

describe("Interactive UI upgrade components", () => {
  it("PipelineStepper reflects running progress and succeeded state", () => {
    const { rerender } = render(<PipelineStepper status="running" stage="verify_claims" />);
    const bar = screen.getByRole("progressbar");
    expect(Number(bar.getAttribute("aria-valuenow"))).toBeGreaterThan(50);
    expect(screen.getByText("Summarize & Verify")).toBeInTheDocument();

    rerender(<PipelineStepper status="succeeded" stage="complete" />);
    expect(Number(screen.getByRole("progressbar").getAttribute("aria-valuenow"))).toBe(100);
  });

  it("EvidenceSummaryBar counts coverage/claims and triggers interactive filter", () => {
    const onFilter = vi.fn();
    render(
      <EvidenceSummaryBar
        papers={[
          {
            source_coverage: { status: "full_text" },
            claims: [
              { verification_status: "supported" },
              { verification_status: "contradicted" },
            ],
          },
          {
            source_coverage: { status: "abstract_only" },
            claims: [],
          },
        ]}
        onFilterPapers={onFilter}
      />
    );
    expect(screen.getByText("2 papers")).toBeInTheDocument();
    expect(screen.getByText("2 claims")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Contradicted/i }));
    expect(onFilter).toHaveBeenCalledWith("contradicted");
  });

  it("CommandPalette filters runs and navigates on selection", () => {
    const onNavigate = vi.fn();
    const onOpenRun = vi.fn();
    const onClose = vi.fn();
    render(
      <CommandPalette
        open
        onClose={onClose}
        runs={[{ id: "r1", topic: "Graph Neural Networks", status: "succeeded", paper_count: 4 }]}
        onNavigate={onNavigate}
        onOpenRun={onOpenRun}
      />
    );
    const input = screen.getByPlaceholderText(/Jump to a page or search research runs/i);
    fireEvent.change(input, { target: { value: "Graph" } });
    fireEvent.click(screen.getByRole("option", { name: /Graph Neural Networks/i }));
    expect(onOpenRun).toHaveBeenCalledWith("r1");
    expect(onClose).toHaveBeenCalled();
  });
});
