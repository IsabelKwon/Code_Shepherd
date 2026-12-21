/**
 * FE TDD — SHA256 duplicate detection + DuplicateModal
 */

import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { checkDuplicate } from "../lib/kmsApi";
import { DuplicateModal } from "../components/DuplicateModal";

// ── FE-2: checkDuplicate API function ─────────────────────────────────────────────

describe("checkDuplicate API", () => {
  it("kmsApi has a checkDuplicate function", () => {
    expect(typeof checkDuplicate).toBe("function");
  });
});

// ── FE-3: DuplicateModal component ─────────────────────────────────────────────

describe("DuplicateModal — identical case", () => {
  const identicalDoc = {
    doc_id: "doc-001",
    original_filename: "company-policy.pdf",
    upload_status: "stored",
    created_at: "2026-06-01T00:00:00",
  };

  it("shows the identical document warning", () => {
    render(
      <DuplicateModal
        type="identical"
        existingDoc={identicalDoc}
        onKeepExisting={vi.fn()}
        onReupload={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(screen.getByText(/The same file is already/)).toBeInTheDocument();
  });

  it("has a [View existing document] button", () => {
    render(
      <DuplicateModal
        type="identical"
        existingDoc={{ ...identicalDoc, created_at: null }}
        onKeepExisting={vi.fn()}
        onReupload={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(screen.getByText(/View existing document/)).toBeInTheDocument();
  });

  it("calls onReupload when [Upload anyway] is clicked", () => {
    const onReupload = vi.fn();
    render(
      <DuplicateModal
        type="identical"
        existingDoc={{ ...identicalDoc, created_at: null }}
        onKeepExisting={vi.fn()}
        onReupload={onReupload}
        onCancel={vi.fn()}
      />
    );
    fireEvent.click(screen.getByText(/Upload anyway/));
    expect(onReupload).toHaveBeenCalledTimes(1);
  });
});

describe("DuplicateModal — modified case", () => {
  const modifiedDoc = {
    doc_id: "doc-002",
    original_filename: "existing_document.pdf",
    upload_status: "stored",
    created_at: "2026-05-15T00:00:00",
  };

  it("shows the revised version message", () => {
    render(
      <DuplicateModal
        type="modified"
        existingDoc={modifiedDoc}
        onKeepExisting={vi.fn()}
        onReplace={vi.fn()}
        onAddNew={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(screen.getByText(/same name.*different content/)).toBeInTheDocument();
  });

  it("calls onReplace when [Replace existing version] is clicked", () => {
    const onReplace = vi.fn();
    render(
      <DuplicateModal
        type="modified"
        existingDoc={{ ...modifiedDoc, created_at: null }}
        onKeepExisting={vi.fn()}
        onReplace={onReplace}
        onAddNew={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    fireEvent.click(screen.getByText(/Replace existing version/));
    expect(onReplace).toHaveBeenCalledTimes(1);
  });

  it("calls onAddNew when [Add as a new version] is clicked", () => {
    const onAddNew = vi.fn();
    render(
      <DuplicateModal
        type="modified"
        existingDoc={{ ...modifiedDoc, created_at: null }}
        onKeepExisting={vi.fn()}
        onReplace={vi.fn()}
        onAddNew={onAddNew}
        onCancel={vi.fn()}
      />
    );
    fireEvent.click(screen.getByText(/Add as a new version/));
    expect(onAddNew).toHaveBeenCalledTimes(1);
  });
});

// ── FE-4: DocumentUpload branches ────────────────────────────────────────────────

vi.mock("../lib/kmsApi", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/kmsApi")>();
  return {
    ...actual,
    checkDuplicate: vi.fn().mockResolvedValue({ status: "new", existing_doc: null }),
    uploadDocument: vi.fn().mockResolvedValue({
      doc_id: "new-001", status: "processing", message: "ok", hitl_required: false, chunk_count: 0,
    }),
    listDocuments: vi.fn().mockResolvedValue({ docs: [], total: 0, limit: 20, offset: 0 }),
    replaceDocument: vi.fn().mockResolvedValue({
      new_doc_id: "new-002", old_doc_id: "old-001", status: "processing", message: "ok",
    }),
  };
});

vi.mock("../lib/hitlApi", () => ({
  listHitlQueue: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 20, offset: 0 }),
}));

vi.mock("../lib/fileHash", () => ({
  computeFileHash: vi.fn().mockResolvedValue("abc123" + "0".repeat(58)),
}));

import { DocumentUpload } from "../components/DocumentUpload";

describe("DocumentUpload — duplicate check flow", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("uploads without a modal after selecting a file in the new case", async () => {
    const { checkDuplicate: mockCheck, uploadDocument: mockUpload } = await import("../lib/kmsApi");
    (mockCheck as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "new", existing_doc: null });

    render(<DocumentUpload />);

    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["content"], "new.pdf")] } });

    await waitFor(() => {
      expect(screen.queryByText(/The same file is already/)).toBeNull();
      expect(screen.queryByText(/same name/)).toBeNull();
    }, { timeout: 3000 });

    expect(mockUpload).toHaveBeenCalled();
  });

  it("shows DuplicateModal in the identical case", async () => {
    const { checkDuplicate: mockCheck } = await import("../lib/kmsApi");
    (mockCheck as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "identical",
      existing_doc: { doc_id: "doc-001", original_filename: "test.pdf", upload_status: "stored", created_at: null },
    });

    render(<DocumentUpload />);

    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "test.pdf")] } });

    await waitFor(() => {
      expect(screen.getByText(/The same file is already/)).toBeInTheDocument();
    }, { timeout: 3000 });
  });

  it("shows the revised version modal in the modified case", async () => {
    const { checkDuplicate: mockCheck } = await import("../lib/kmsApi");
    (mockCheck as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "modified",
      existing_doc: { doc_id: "doc-002", original_filename: "existing.pdf", upload_status: "stored", created_at: null },
    });

    render(<DocumentUpload />);

    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["changed"], "existing.pdf")] } });

    await waitFor(() => {
      expect(screen.getByText(/same name.*different content/)).toBeInTheDocument();
    }, { timeout: 3000 });
  });
});
