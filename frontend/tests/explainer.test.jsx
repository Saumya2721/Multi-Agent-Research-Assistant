import "@testing-library/jest-dom";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ExplainerPanel from "../src/components/ExplainerPanel.jsx";

vi.mock("../src/lib/api.js", () => ({
  listExplainers: vi.fn(),
  createExplainer: vi.fn(),
  updateExplainer: vi.fn(),
  renderExplainer: vi.fn(),
  deleteExplainer: vi.fn(),
  downloadExplainerScript: vi.fn(),
  getExplainerVideoUrl: vi.fn(() => "http://localhost:8000/runs/r1/explainers/e1/video"),
}));

import * as api from "../src/lib/api.js";

describe("ExplainerPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("generates storyboard & validated Manim code, shows curated chunks, and explains offline MP4 rendering", async () => {
    api.listExplainers.mockResolvedValue([]);
    api.createExplainer.mockResolvedValue({
      id: "e1",
      run_id: "r1",
      title: "Explainer: Graph RAG",
      expertise_level: "beginner",
      use_latex: false,
      duration_seconds: 22,
      scene_class: "PaperExplainer",
      validation_status: "valid",
      validation_errors: [],
      validation_warnings: [],
      render_status: "not_requested",
      manim_code: "from manim import *\nclass PaperExplainer(Scene):\n    def construct(self): pass",
      storyboard: {
        title: "Explainer: Graph RAG",
        total_duration_seconds: 22,
        curation: { total_candidates: 5, rationale: "Picked method and results chunks." },
        curated_chunks: [
          { chunk_id: "c1", title: "Graph RAG", section: "Method", excerpt: "Combines graph and vectors." },
        ],
        scenes: [
          { id: "s1", title: "Overview", duration_seconds: 10, narration: "Intro line.", visual_plan: "Title card" },
          { id: "s2", title: "Method", duration_seconds: 12, narration: "Graph + vector.", visual_plan: "Two boxes" },
        ],
      },
    });

    render(
      <ExplainerPanel
        runId="r1"
        papers={[{ paper_id: "p1", title: "Graph RAG" }]}
        defaultLevel="beginner"
        manimRenderEnabled={false}
      />
    );

    expect(await screen.findByText(/No explainer generated yet/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Generate Storyboard & Code/i }));

    expect(await screen.findByText(/AST Valid \(PaperExplainer\)/)).toBeInTheDocument();
    expect(screen.getByText(/Curated Source Chunks \(1 selected of 5\)/)).toBeInTheDocument();
    expect(screen.getByText(/Server-side MP4 rendering is off/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Scene 1 title")).toHaveValue("Overview");

    // Reorder scenes and trigger regenerate
    api.updateExplainer.mockResolvedValue({
      ...api.createExplainer.mock.results[0].value,
    });
    fireEvent.click(screen.getByLabelText("Move scene 1 down"));
    expect(screen.getByLabelText("Scene 1 title")).toHaveValue("Method");

    fireEvent.click(screen.getByRole("button", { name: /Regenerate Script/i }));
    await waitFor(() => expect(api.updateExplainer).toHaveBeenCalled());
  });
});
