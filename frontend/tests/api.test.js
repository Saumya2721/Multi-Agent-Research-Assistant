import { beforeEach, describe, expect, it, vi } from "vitest";
import { createRun, getReport, listRuns, sendChatQuestion } from "../src/lib/api.js";

describe("API Client", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("sends Authorization header and parses JSON response", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => [{ id: "r1", topic: "RAG" }],
    });
    vi.stubGlobal("fetch", fetchMock);

    const runs = await listRuns("jwt-123");
    expect(runs).toHaveLength(1);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/runs\?limit=30$/),
      expect.objectContaining({
        headers: expect.objectContaining({ Authorization: "Bearer jwt-123" }),
      })
    );
  });

  it("throws server error detail on non-OK response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 409,
        json: async () => ({ detail: "RAG not indexed" }),
      })
    );

    await expect(sendChatQuestion("jwt-123", "r1", "Question?")).rejects.toThrow("RAG not indexed");
  });

  it("posts createRun and fetches getReport", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 202,
        json: async () => ({ id: "r2", topic: "Agents" }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ run_id: "r2", synthesis: "Done" }),
      });
    vi.stubGlobal("fetch", fetchMock);

    const created = await createRun("jwt-123", "Agents", 6);
    expect(created.id).toBe("r2");
    const report = await getReport("jwt-123", "r2");
    expect(report.synthesis).toBe("Done");
  });
});
