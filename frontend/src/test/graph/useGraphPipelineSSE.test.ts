import { renderHook, act, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { useGraphPipelineSSE } from "@/hooks/useGraphPipelineSSE";

class MockEventSource {
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  static instance: MockEventSource;

  constructor() {
    MockEventSource.instance = this;
  }

  close = vi.fn();

  emit(data: object) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }

  open() {
    this.onopen?.();
  }
}

vi.mock("@/lib/graphPipelineApi", () => ({
  graphPipelineApi: {
    subscribeSSE: (_sessionId: string) => {
      return new MockEventSource();
    },
  },
}));

describe("useGraphPipelineSSE", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("does not create an EventSource when sessionId is null", () => {
    // Arrange / Act
    const { result } = renderHook(() =>
      useGraphPipelineSSE({
        sessionId: null,
        onLog: vi.fn(),
        onFinished: vi.fn(),
        onError: vi.fn(),
      })
    );
    // Assert
    expect(result.current.isConnected).toBe(false);
    expect(MockEventSource.instance).toBeUndefined();
  });

  it("updates stepStatuses on a step_update event", async () => {
    // Arrange
    const { result } = renderHook(() =>
      useGraphPipelineSSE({
        sessionId: "sess-123",
        onLog: vi.fn(),
        onFinished: vi.fn(),
        onError: vi.fn(),
      })
    );
    // Act
    act(() => {
      MockEventSource.instance.emit({ type: "step_update", step: "Crawler", status: "DONE" });
    });
    // Assert
    await waitFor(() => {
      expect(result.current.stepStatuses.Crawler).toBe("DONE");
    });
  });

  it("calls the onLog callback on a log event", async () => {
    // Arrange
    const onLog = vi.fn();
    renderHook(() =>
      useGraphPipelineSSE({
        sessionId: "sess-456",
        onLog,
        onFinished: vi.fn(),
        onError: vi.fn(),
      })
    );
    // Act
    act(() => {
      MockEventSource.instance.emit({ type: "log", agent: "Crawler", message: "Crawling started" });
    });
    // Assert
    await waitFor(() => {
      expect(onLog).toHaveBeenCalledWith(expect.stringContaining("Crawling started"));
    });
  });

  it("calls onFinished and then closes the EventSource on a finished event", async () => {
    // Arrange
    const onFinished = vi.fn();
    renderHook(() =>
      useGraphPipelineSSE({
        sessionId: "sess-789",
        onLog: vi.fn(),
        onFinished,
        onError: vi.fn(),
      })
    );
    // Act
    act(() => {
      MockEventSource.instance.emit({ type: "finished" });
    });
    // Assert
    await waitFor(() => {
      expect(onFinished).toHaveBeenCalledOnce();
      expect(MockEventSource.instance.close).toHaveBeenCalled();
    });
  });

  it("passes doc_id/url/suggestions to the onMetadataRequired callback on a metadata_required event", async () => {
    // Arrange
    const onMetadataRequired = vi.fn();
    renderHook(() =>
      useGraphPipelineSSE({
        sessionId: "sess-meta",
        onLog: vi.fn(),
        onFinished: vi.fn(),
        onError: vi.fn(),
        onMetadataRequired,
      })
    );
    // Act
    act(() => {
      MockEventSource.instance.emit({
        type: "metadata_required",
        doc_id: "doc_new123",
        url: "https://docs.astro.build/",
        suggestions: ["Astro", "NestJS"],
      });
    });
    // Assert
    await waitFor(() => {
      expect(onMetadataRequired).toHaveBeenCalledWith({
        doc_id: "doc_new123",
        url: "https://docs.astro.build/",
        suggestions: ["Astro", "NestJS"],
      });
    });
  });

  it("passes reason to the onSkipped callback on a step_update SKIPPED event", async () => {
    // Arrange
    const onSkipped = vi.fn();
    const { result } = renderHook(() =>
      useGraphPipelineSSE({
        sessionId: "sess-skip",
        onLog: vi.fn(),
        onFinished: vi.fn(),
        onError: vi.fn(),
        onSkipped,
      })
    );
    // Act
    act(() => {
      MockEventSource.instance.emit({
        type: "step_update",
        agent: "Prescan",
        status: "SKIPPED",
        reason: "Document already processed (doc_id=doc_dup123, state=COMMITTED) - skipping the pipeline.",
      });
    });
    // Assert
    await waitFor(() => {
      expect(result.current.stepStatuses.Input).toBe("PENDING");
      expect(onSkipped).toHaveBeenCalledWith(
        "Document already processed (doc_id=doc_dup123, state=COMMITTED) - skipping the pipeline."
      );
    });
  });

  it("sets stepStatuses to FAILED and passes step/reason to onStepFailed on a step_update FAILED event", async () => {
    // Arrange
    const onStepFailed = vi.fn();
    const { result } = renderHook(() =>
      useGraphPipelineSSE({
        sessionId: "sess-noconcepts",
        onLog: vi.fn(),
        onFinished: vi.fn(),
        onError: vi.fn(),
        onStepFailed,
      })
    );
    // Act
    act(() => {
      MockEventSource.instance.emit({
        type: "step_update",
        step: "Extractor",
        status: "FAILED",
        reason: "No analyzable key concept (anti-pattern/weakness) was found in the page body.",
      });
    });
    // Assert
    await waitFor(() => {
      expect(result.current.stepStatuses.Extractor).toBe("FAILED");
      expect(onStepFailed).toHaveBeenCalledWith(
        "Extractor",
        "No analyzable key concept (anti-pattern/weakness) was found in the page body."
      );
    });
  });
});
