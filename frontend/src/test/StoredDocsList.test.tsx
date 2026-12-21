/**
 * Phase 3 TDD — StoredDocsList metadata columns
 * RED: tests that must fail before the neo4j_synced, category and doc_complexity columns are added
 */

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import KmsManagePage from "../pages/kms/KmsManagePage";
import { listDocuments } from "../lib/kmsApi";

const MOCK_STORED_DOCS = [
  {
    doc_id: "doc-001",
    title: "Test document",
    file_type: "pdf",
    status: "stored",
    created_at: "2026-06-02T00:00:00Z",
    neo4j_synced: true,
    category: "온보딩",
    doc_complexity: "HIGH",
  },
  {
    doc_id: "doc-002",
    title: "Second document",
    file_type: "docx",
    status: "stored",
    created_at: "2026-06-01T00:00:00Z",
    neo4j_synced: false,
    category: "기술 문서",
    doc_complexity: "LOW",
  },
];

vi.mock("../lib/kmsApi", () => ({
  listDocuments: vi.fn().mockImplementation((status: string) => {
    if (status === "stored") {
      return Promise.resolve({ docs: MOCK_STORED_DOCS, total: 2, limit: 20, offset: 0 });
    }
    return Promise.resolve({ docs: [], total: 0, limit: 20, offset: 0 });
  }),
}));

async function renderStoredTab() {
  render(<KmsManagePage />);
  const storedTab = screen.getByText(/Stored Documents/);
  fireEvent.click(storedTab);
  await screen.findByText("Test document");
}

describe("StoredDocsList — metadata columns", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows the Category column header", async () => {
    await renderStoredTab();
    expect(screen.getByRole("columnheader", { name: "Category" })).toBeInTheDocument();
  });

  it("shows the Complexity column header", async () => {
    await renderStoredTab();
    expect(screen.getByRole("columnheader", { name: "Complexity" })).toBeInTheDocument();
  });

  it("shows the Neo4j column header", async () => {
    await renderStoredTab();
    expect(screen.getByRole("columnheader", { name: "Neo4j" })).toBeInTheDocument();
  });

  it("shows the document's category value", async () => {
    await renderStoredTab();
    expect(screen.getByText("온보딩")).toBeInTheDocument();
  });

  it("shows the document's complexity value", async () => {
    await renderStoredTab();
    expect(screen.getByText("HIGH")).toBeInTheDocument();
  });

  it("shows the Neo4j sync state (true → checkmark, false → dash)", async () => {
    await renderStoredTab();
    const cells = screen.getAllByTestId("neo4j-sync-cell");
    expect(cells[0]).toHaveTextContent("✓");
    expect(cells[1]).toHaveTextContent("-");
  });
});

describe("StoredDocsList — pagination (stored + stored_partial combined)", () => {
  const makeDoc = (id: string, status: "stored" | "stored_partial") => ({
    doc_id: `doc-page-${id}`,
    title: `Page document ${id}`,
    file_type: "pdf",
    status,
    created_at: `2026-01-${String((parseInt(id) || 1) % 28 + 1).padStart(2, "0")}T00:00:00Z`,
    neo4j_synced: null as boolean | null,
    category: null as string | null,
    doc_complexity: null as string | null,
  });

  const STORED_21 = Array.from({ length: 21 }, (_, i) => makeDoc(String(i + 1), "stored"));
  const PARTIAL_2 = [makeDoc("p1", "stored_partial"), makeDoc("p2", "stored_partial")];

  beforeEach(() => {
    vi.mocked(listDocuments).mockImplementation((status?: string) => {
      if (status === "stored") {
        return Promise.resolve({ docs: STORED_21, total: 21, limit: 20, offset: 0 });
      }
      if (status === "stored_partial") {
        return Promise.resolve({ docs: PARTIAL_2, total: 2, limit: 20, offset: 0 });
      }
      return Promise.resolve({ docs: [], total: 0, limit: 20, offset: 0 });
    });
  });

  it("the total count is the sum of stored + stored_partial (23)", async () => {
    render(<KmsManagePage />);
    fireEvent.click(screen.getByText(/Stored Documents/));
    // Sorted DESC, the newest document (id=21) is at the top of the first page
    await screen.findByText("Page document 21");
    const totalLabels = screen.getAllByText("23 total");
    expect(totalLabels.length).toBeGreaterThan(0);
  });

  it("shows at most STORED_PAGE (20) items on the first page", async () => {
    render(<KmsManagePage />);
    fireEvent.click(screen.getByText(/Stored Documents/));
    // id=21 is first, id=2 is last — id=1,p1,p2 are on page 2
    await screen.findByText("Page document 21");
    // 21 stored + 2 stored_partial = 23 → the first page must show at most 20
    const titleCells = screen.getAllByText(/^Page document /);
    expect(titleCells.length).toBeLessThanOrEqual(20);
  });
});

describe("DocListItem type — metadata fields", () => {
  it("the DocListItem type has neo4j_synced/category/doc_complexity fields", () => {
    const item: import("../types/kms").DocListItem = {
      doc_id: "x",
      title: "T",
      file_type: "pdf",
      status: "stored",
      created_at: "2026-01-01",
      neo4j_synced: true,
      category: "test",
      doc_complexity: "LOW",
    };
    expect(item.neo4j_synced).toBe(true);
    expect(item.category).toBe("test");
    expect(item.doc_complexity).toBe("LOW");
  });
});

describe("StoredDocsList — API call parameters", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(listDocuments).mockResolvedValue({ docs: [], total: 0, limit: 20, offset: 0 });
  });

  it("calls listDocuments with limit=10000 when the stored tab is clicked", async () => {
    render(<KmsManagePage />);
    fireEvent.click(screen.getByText(/Stored Documents/));
    await waitFor(() => {
      expect(vi.mocked(listDocuments)).toHaveBeenCalledWith("stored", 10000, 0);
    });
  });

  it("also calls stored_partial with limit=10000", async () => {
    render(<KmsManagePage />);
    fireEvent.click(screen.getByText(/Stored Documents/));
    await waitFor(() => {
      expect(vi.mocked(listDocuments)).toHaveBeenCalledWith("stored_partial", 10000, 0);
    });
  });

  it("shows an error banner on an API error", async () => {
    vi.mocked(listDocuments).mockRejectedValue(new Error("limit must be between 1~10000: 99999"));
    render(<KmsManagePage />);
    fireEvent.click(screen.getByText(/Stored Documents/));
    await screen.findByText(/limit must be between 1~10000/);
  });
});
