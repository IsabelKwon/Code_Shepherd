/**
 * Phase 2 TDD — SplitView (original PDF | rendered Markdown)
 * RED: tests that must fail before the implementation
 */

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { SplitView } from "../components/SplitView";

const MOCK_MARKDOWN = `# Test document\n\nThis is **markdown** content.\n\n## Section 2\n\n- Item 1\n- Item 2`;

const MOCK_PAGE_IMAGES = [
  { page: 1, url: "https://example.com/page1.png" },
  { page: 2, url: "https://example.com/page2.png" },
  { page: 3, url: "https://example.com/page3.png" },
];

describe("SplitView — PDF | Markdown split view", () => {
  it("renders the split-view container", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    expect(screen.getByTestId("split-view")).toBeInTheDocument();
  });

  it("renders the PDF panel", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    expect(screen.getByTestId("pdf-panel")).toBeInTheDocument();
  });

  it("renders the Markdown panel", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    expect(screen.getByTestId("markdown-panel")).toBeInTheDocument();
  });

  it("renders Markdown as HTML (react-markdown)", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    const panel = screen.getByTestId("markdown-panel");
    expect(panel.querySelector("h1")).toBeInTheDocument();
    expect(panel.querySelector("strong")).toBeInTheDocument();
  });

  it("shows the first page image", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    const img = screen.getByTestId("pdf-page-image");
    expect(img).toHaveAttribute("src", "https://example.com/page1.png");
  });

  it("renders the page number buttons", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    expect(screen.getByTestId("page-btn-1")).toBeInTheDocument();
    expect(screen.getByTestId("page-btn-2")).toBeInTheDocument();
    expect(screen.getByTestId("page-btn-3")).toBeInTheDocument();
  });

  it("switches to the matching page image when a page button is clicked", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    fireEvent.click(screen.getByTestId("page-btn-2"));
    const img = screen.getByTestId("pdf-page-image");
    expect(img).toHaveAttribute("src", "https://example.com/page2.png");
  });

  it("shows a message when there are no pageImages", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={[]} />);
    expect(screen.getByTestId("pdf-panel")).toHaveTextContent(/No page images/);
  });

  it("shows the current page number", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} />);
    expect(screen.getByTestId("current-page-indicator")).toHaveTextContent("1 / 3");
  });
});

describe("getPageImages API", () => {
  it("hitlApi exports the getPageImages function", async () => {
    const module = await import("../lib/hitlApi");
    expect(typeof module.getPageImages).toBe("function");
  });
});

describe("SplitView — rawText fallback (shows the TXT/MD original)", () => {
  const RAW_TEXT = "This is the original text content.\nThis is the second line.";

  it("renders raw-text-panel when there is rawText but no pageImages", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={[]} rawText={RAW_TEXT} />);
    expect(screen.getByTestId("raw-text-panel")).toBeInTheDocument();
  });

  it("shows the rawText content in raw-text-panel", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={[]} rawText={RAW_TEXT} />);
    expect(screen.getByTestId("raw-text-panel")).toHaveTextContent("This is the original text content.");
  });

  it("shows the image instead of rawText when there are pageImages", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={MOCK_PAGE_IMAGES} rawText={RAW_TEXT} />);
    expect(screen.queryByTestId("raw-text-panel")).not.toBeInTheDocument();
    expect(screen.getByTestId("pdf-page-image")).toBeInTheDocument();
  });

  it("shows a message when there are neither pageImages nor rawText", () => {
    render(<SplitView markdown={MOCK_MARKDOWN} pageImages={[]} />);
    expect(screen.getByTestId("pdf-panel")).toHaveTextContent(/No page images/);
    expect(screen.queryByTestId("raw-text-panel")).not.toBeInTheDocument();
  });
});
