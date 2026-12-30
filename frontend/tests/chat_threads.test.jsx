import "@testing-library/jest-dom";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import FollowUpChat from "../src/components/FollowUpChat.jsx";

describe("FollowUpChat multi-thread controls", () => {
  it("renders threads, quick chips, and token pill when indexed", () => {
    const onSelectThread = vi.fn();
    const onCreateThread = vi.fn();
    const onQuickChip = vi.fn();
    const onDeleteThread = vi.fn();

    render(
      <FollowUpChat
        ragStatus="indexed"
        threads={[
          { id: "t1", title: "General" },
          { id: "t2", title: "Limitations" },
        ]}
        activeThreadId="t1"
        threadMemory={{
          estimated_tokens: 420,
          max_total_tokens: 6000,
          has_summary: true,
          summary: "Earlier turns covered RAG metrics.",
        }}
        messages={[]}
        chatInput=""
        onChatInputChange={vi.fn()}
        onSubmit={vi.fn()}
        onSelectThread={onSelectThread}
        onCreateThread={onCreateThread}
        onDeleteThread={onDeleteThread}
        onQuickChip={onQuickChip}
      />
    );

    expect(screen.getByText(/420 \/ 6000 tokens · Summary active/)).toBeInTheDocument();
    fireEvent.click(screen.getByText(/420 \/ 6000 tokens/));
    expect(screen.getByText("Earlier turns covered RAG metrics.")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Limitations"));
    expect(onSelectThread).toHaveBeenCalledWith("t2");

    fireEvent.click(screen.getByText("New Chat"));
    expect(onCreateThread).toHaveBeenCalled();

    fireEvent.click(screen.getByText("Compare methods"));
    expect(onQuickChip).toHaveBeenCalledWith("Compare methods");

    fireEvent.click(screen.getByLabelText("Delete General"));
    expect(onDeleteThread).toHaveBeenCalledWith({ id: "t1", title: "General" });
  });

  it("supports undo delete toast, undo last turn, and inline edit", async () => {
    const onUndoDeleteThread = vi.fn();
    const onUndoLastTurn = vi.fn();
    const onEditMessage = vi.fn().mockResolvedValue(undefined);

    render(
      <FollowUpChat
        ragStatus="indexed"
        threads={[{ id: "t1", title: "General" }]}
        activeThreadId="t1"
        deletedThreadToast={{ id: "t2", title: "Old Chat" }}
        messages={[
          { id: "m1", role: "user", content: "Original question", sources: [] },
          { id: "m2", role: "assistant", content: "Original answer", sources: [] },
        ]}
        chatInput=""
        onChatInputChange={vi.fn()}
        onSubmit={vi.fn()}
        onUndoDeleteThread={onUndoDeleteThread}
        onUndoLastTurn={onUndoLastTurn}
        onEditMessage={onEditMessage}
      />
    );

    fireEvent.click(screen.getByText("Undo"));
    expect(onUndoDeleteThread).toHaveBeenCalled();

    fireEvent.click(screen.getByText("Undo Turn"));
    expect(onUndoLastTurn).toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText("Edit message"));
    const box = screen.getByDisplayValue("Original question");
    fireEvent.change(box, { target: { value: "Edited question" } });
    fireEvent.click(screen.getByText("Save & Regenerate"));
    await waitFor(() => {
      expect(onEditMessage).toHaveBeenCalledWith("m1", "Edited question");
    });
  });
});
