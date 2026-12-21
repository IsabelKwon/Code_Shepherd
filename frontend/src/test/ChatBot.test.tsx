/**
 * Phase 1 TDD — ChatBot 3-panel layout
 * RED: tests that must fail before the implementation
 */

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ChatBot } from "../components/ChatBot";

vi.mock("../lib/chatApi", () => ({
  fetchChat: vi.fn().mockResolvedValue({
    answer: "This is a test answer.",
    intent: "general",
    storages: ["pgvector"],
    sources: [
      {
        source_type: "pgvector",
        doc_title: "Test document",
        content: "Part of the content",
        score: 0.92,
      },
    ],
  }),
}));

describe("ChatBot — 3-panel layout", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("renders the recent questions sidebar", () => {
    render(<ChatBot />);
    expect(screen.getByTestId("recent-questions-panel")).toBeInTheDocument();
  });

  it("renders the chat area", () => {
    render(<ChatBot />);
    expect(screen.getByTestId("chat-panel")).toBeInTheDocument();
  });

  it("renders the sources sidebar", () => {
    render(<ChatBot />);
    expect(screen.getByTestId("source-docs-panel")).toBeInTheDocument();
  });

  it("shows an empty-state message when there are no recent questions", () => {
    render(<ChatBot />);
    expect(screen.getByText(/No recent questions/)).toBeInTheDocument();
  });

  it("adds a question to the recent questions panel after sending", async () => {
    render(<ChatBot />);

    const textarea = screen.getByPlaceholderText(/Ask a question/);
    fireEvent.change(textarea, { target: { value: "What is an N+1 query?" } });
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: false });

    await waitFor(() => {
      expect(screen.getByTestId("recent-question-item")).toBeInTheDocument();
    });
  });

  it("fills the input when a recent question is clicked", async () => {
    localStorage.setItem(
      "chatbot-recent-questions",
      JSON.stringify(["How do I prevent N+1 queries?"])
    );

    render(<ChatBot />);

    const questionItem = screen.getByTestId("recent-question-item");
    fireEvent.click(questionItem);

    const textarea = screen.getByPlaceholderText(/Ask a question/);
    expect((textarea as HTMLTextAreaElement).value).toBe("How do I prevent N+1 queries?");
  });

  it("shows sources in the sources panel when the answer has them", async () => {
    render(<ChatBot />);

    const textarea = screen.getByPlaceholderText(/Ask a question/);
    fireEvent.change(textarea, { target: { value: "Test question" } });
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: false });

    await waitFor(() => {
      const panel = screen.getByTestId("source-docs-panel");
      expect(panel).toHaveTextContent("Test document");
    });
  });
});
