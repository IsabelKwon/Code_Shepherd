import { renderHook, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { useGraphStagingApproval } from "@/hooks/useGraphStagingApproval";
import { graphPipelineApi } from "@/lib/graphPipelineApi";
import type { StagingConcept } from "@/types/graphPipeline";

vi.mock("@/lib/graphPipelineApi", () => ({
  graphPipelineApi: {
    getStaging: vi.fn(),
    getDiff: vi.fn(),
    approveAll: vi.fn(),
    rejectAll: vi.fn(),
    approveSingle: vi.fn(),
    rejectSingle: vi.fn(),
    commit: vi.fn(),
  },
}));

const mockItems: StagingConcept[] = [
  {
    id: "concept-1",
    name: "New Concept",
    status: "DRAFT",
    domains: ["security"],
    staging_id: 42,
    state: "DRAFT",
    infer_action: "NEW",
  },
];

function makeAxiosError(status: number) {
  return Object.assign(new Error("request failed"), {
    isAxiosError: true,
    response: { status },
  });
}

describe("useGraphStagingApproval", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  async function setupWithStagingItems() {
    vi.mocked(graphPipelineApi.getStaging).mockResolvedValue({
      data: { items: mockItems },
    } as never);
    vi.mocked(graphPipelineApi.getDiff).mockResolvedValue({
      data: { draft: 1, approved: 0, committed: 0 },
    } as never);

    const onToast = vi.fn();
    const { result } = renderHook(() =>
      useGraphStagingApproval({ sessionId: "sess-1", onToast })
    );
    await act(async () => {
      await result.current.fetchStaging();
    });
    return { result, onToast };
  }

  it("immediately sets the item's state in stagingItems to APPROVED when approveSingle is called", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.approveSingle).mockResolvedValue({} as never);
    const { result } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.approveSingle(42);
    });

    // Assert
    expect(result.current.stagingItems[0].state).toBe("APPROVED");
  });

  it("calls onToast('success', ...) when approveSingle succeeds", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.approveSingle).mockResolvedValue({} as never);
    const { result, onToast } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.approveSingle(42);
    });

    // Assert
    expect(onToast).toHaveBeenCalledWith("success", "Concept approved.");
  });

  it("rolls back + calls onToast('warning', ...) on an approveSingle 409 error", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.approveSingle).mockRejectedValue(makeAxiosError(409));
    const { result, onToast } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.approveSingle(42);
    });

    // Assert
    expect(result.current.stagingItems[0].state).toBe("DRAFT");
    expect(onToast).toHaveBeenCalledWith(
      "warning",
      "Another user is processing this. Please try again shortly."
    );
  });

  it("rolls back + calls onToast('error', ...) on a generic approveSingle error", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.approveSingle).mockRejectedValue(new Error("network error"));
    const { result, onToast } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.approveSingle(42);
    });

    // Assert
    expect(result.current.stagingItems[0].state).toBe("DRAFT");
    expect(onToast).toHaveBeenCalledWith("error", "Failed to approve.");
  });

  it("immediately sets the item's state in stagingItems to REJECTED when rejectSingle is called", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.rejectSingle).mockResolvedValue({} as never);
    const { result } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.rejectSingle(42);
    });

    // Assert
    expect(result.current.stagingItems[0].state).toBe("REJECTED");
  });

  it("calls onToast('info', ...) when rejectSingle succeeds", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.rejectSingle).mockResolvedValue({} as never);
    const { result, onToast } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.rejectSingle(42);
    });

    // Assert
    expect(onToast).toHaveBeenCalledWith("info", "Concept rejected.");
  });

  it("rolls back + calls onToast('warning', ...) on a rejectSingle 409 error", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.rejectSingle).mockRejectedValue(makeAxiosError(409));
    const { result, onToast } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.rejectSingle(42);
    });

    // Assert
    expect(result.current.stagingItems[0].state).toBe("DRAFT");
    expect(onToast).toHaveBeenCalledWith(
      "warning",
      "Another user is processing this. Please try again shortly."
    );
  });

  it("rolls back + calls onToast('error', ...) on a generic rejectSingle error", async () => {
    // Arrange
    vi.mocked(graphPipelineApi.rejectSingle).mockRejectedValue(new Error("network error"));
    const { result, onToast } = await setupWithStagingItems();

    // Act
    await act(async () => {
      await result.current.rejectSingle(42);
    });

    // Assert
    expect(result.current.stagingItems[0].state).toBe("DRAFT");
    expect(onToast).toHaveBeenCalledWith("error", "Failed to reject.");
  });
});
