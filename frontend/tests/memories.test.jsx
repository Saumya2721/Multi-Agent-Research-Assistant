import "@testing-library/jest-dom";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import MemoriesPage from "../src/pages/MemoriesPage.jsx";

const apiMocks = vi.hoisted(() => ({
  listMemories: vi.fn(),
  createMemory: vi.fn(),
  updateMemory: vi.fn(),
  deleteMemory: vi.fn(),
  downloadMemoriesExport: vi.fn(),
}));

vi.mock("../src/lib/api.js", () => apiMocks);

describe("MemoriesPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders auto-extracted and manual memories and supports create/disable/delete", async () => {
    apiMocks.listMemories.mockResolvedValue([
      {
        id: "m1",
        kind: "preference",
        content: "Prefer comparison tables in synthesis.",
        importance: 0.9,
        is_active: true,
        run_id: null,
        metadata: { source: "auto_extracted", rationale: "Formatting preference." },
      },
      {
        id: "m2",
        kind: "decision",
        content: "Exclude synthetic-only benchmarks.",
        importance: 0.85,
        is_active: true,
        run_id: "r1",
        metadata: { source: "manual" },
      },
    ]);
    apiMocks.createMemory.mockResolvedValue({
      id: "m3",
      kind: "fact",
      content: "Working on biomedical RAG thesis.",
      importance: 0.85,
      is_active: true,
      run_id: null,
      metadata: { source: "manual" },
    });
    apiMocks.updateMemory.mockResolvedValue({
      id: "m1",
      kind: "preference",
      content: "Prefer comparison tables in synthesis.",
      importance: 0.9,
      is_active: false,
      run_id: null,
      metadata: { source: "auto_extracted" },
    });
    apiMocks.deleteMemory.mockResolvedValue(undefined);

    render(<MemoriesPage user={{ id: "u1", role: "user" }} onBack={vi.fn()} />);

    expect(await screen.findByText("Prefer comparison tables in synthesis.")).toBeInTheDocument();
    expect(screen.getByText("auto-extracted")).toBeInTheDocument();
    expect(screen.getByText("manual")).toBeInTheDocument();

    // Add memory
    fireEvent.change(
      screen.getByPlaceholderText(/Prefer comparison tables/),
      { target: { value: "Working on biomedical RAG thesis." } }
    );
    fireEvent.click(screen.getByText("Add"));
    await waitFor(() => {
      expect(apiMocks.createMemory).toHaveBeenCalled();
    });
    expect(await screen.findByText("Working on biomedical RAG thesis.")).toBeInTheDocument();

    // Disable m1 (index 1 because newly created m3 is prepended)
    fireEvent.click(screen.getAllByLabelText("Disable memory")[1]);
    await waitFor(() => {
      expect(apiMocks.updateMemory).toHaveBeenCalledWith(null, "m1", { is_active: false });
    });

    // Delete memory
    fireEvent.click(screen.getAllByLabelText("Delete memory")[0]);
    await waitFor(() => {
      expect(apiMocks.deleteMemory).toHaveBeenCalled();
    });
  });

  it("shows privacy exclusion notice for admin users", () => {
    render(<MemoriesPage user={{ id: "a1", role: "admin" }} onBack={vi.fn()} />);
    expect(
      screen.getByText(/Admin accounts are excluded from storing or viewing private research memories/)
    ).toBeInTheDocument();
    expect(apiMocks.listMemories).not.toHaveBeenCalled();
  });
});
