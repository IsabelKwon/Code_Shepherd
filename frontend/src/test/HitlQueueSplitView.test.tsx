/**
 * HitlQueue ItemDetail — SplitView integration TDD
 * RED: clicking "📄 Preview Markdown" must render SplitView (currently renders <pre>)
 */

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { HitlQueue } from "../components/HitlQueue";
import { listHitlQueue, getHitlMarkdown, getPageImages } from "../lib/hitlApi";

vi.mock("../lib/hitlApi", () => ({
  listHitlQueue:   vi.fn(),
  getHitlMarkdown: vi.fn(),
  getPageImages:   vi.fn(),
  approveHitl:     vi.fn(),
  rejectHitl:      vi.fn(),
  reprocessHitl:   vi.fn(),
  suggestCategory: vi.fn(),
  applyCategory:   vi.fn(),
}));

const MOCK_QUEUE_ITEM = {
  queue_id:          "q-001",
  doc_id:            "d-001",
  stage:             "stage2_validate",
  reason:            "Quality score too low",
  quality_score:     0.55,
  issues:            null,
  status:            "pending" as const,
  reviewer_id:       null,
  review_note:       null,
  created_at:        "2026-06-06T00:00:00",
  original_filename: "test.pdf",
  file_type:         "pdf",
  parser_used:       "pymupdf",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(listHitlQueue).mockResolvedValue({
    items: [MOCK_QUEUE_ITEM],
    total: 1,
    limit: 20,
    offset: 0,
  });
  vi.mocked(getHitlMarkdown).mockResolvedValue({
    markdown: "# Test document\n\nThis is the content.",
    path:     "/some/path.md",
  });
  vi.mocked(getPageImages).mockResolvedValue([
    { page: 1, url: "/hitl/queue/q-001/page/1" },
    { page: 2, url: "/hitl/queue/q-001/page/2" },
  ]);
});

async function renderAndOpenSplitView() {
  render(<HitlQueue />);
  await screen.findByText("Quality score too low");
  fireEvent.click(screen.getByText("Quality score too low"));
  fireEvent.click(screen.getByText("📄 Preview Markdown"));
}

describe("HitlQueue ItemDetail — SplitView integration", () => {
  it("renders the split-view container when the Preview Markdown button is clicked", async () => {
    await renderAndOpenSplitView();
    await screen.findByTestId("split-view");
    expect(screen.getByTestId("split-view")).toBeInTheDocument();
  });

  it("shows both pdf-panel and markdown-panel in SplitView", async () => {
    await renderAndOpenSplitView();
    await screen.findByTestId("split-view");
    expect(screen.getByTestId("pdf-panel")).toBeInTheDocument();
    expect(screen.getByTestId("markdown-panel")).toBeInTheDocument();
  });

  it("shows page number buttons when there are page images", async () => {
    await renderAndOpenSplitView();
    await screen.findByTestId("page-btn-1");
    expect(screen.getByTestId("page-btn-1")).toBeInTheDocument();
    expect(screen.getByTestId("page-btn-2")).toBeInTheDocument();
  });

  it("renders the Markdown content with ReactMarkdown (h1 tag)", async () => {
    await renderAndOpenSplitView();
    await screen.findByTestId("split-view");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Test document" })).toBeInTheDocument();
    });
  });

  it("calls getHitlMarkdown and getPageImages at the same time", async () => {
    await renderAndOpenSplitView();
    await screen.findByTestId("split-view");
    expect(vi.mocked(getHitlMarkdown)).toHaveBeenCalledWith("q-001");
    expect(vi.mocked(getPageImages)).toHaveBeenCalledWith("q-001");
  });
});
