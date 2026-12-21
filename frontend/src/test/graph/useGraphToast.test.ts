import { renderHook, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { useGraphToast } from "@/hooks/useGraphToast";

describe("useGraphToast", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("adds an item to the toasts array when addToast is called", () => {
    // Arrange
    const { result } = renderHook(() => useGraphToast());
    // Act
    act(() => {
      result.current.addToast("success", "Task done");
    });
    // Assert
    expect(result.current.toasts).toHaveLength(1);
    expect(result.current.toasts[0].kind).toBe("success");
    expect(result.current.toasts[0].message).toBe("Task done");
  });

  it("removes the toast automatically after 4 seconds", () => {
    // Arrange
    const { result } = renderHook(() => useGraphToast());
    act(() => {
      result.current.addToast("info", "Temporary message");
    });
    expect(result.current.toasts).toHaveLength(1);
    // Act
    act(() => {
      vi.advanceTimersByTime(4000);
    });
    // Assert
    expect(result.current.toasts).toHaveLength(0);
  });

  it("removes the toast with that id immediately when dismiss is called", () => {
    // Arrange
    const { result } = renderHook(() => useGraphToast());
    act(() => {
      result.current.addToast("error", "An error occurred");
    });
    const id = result.current.toasts[0].id;
    // Act
    act(() => {
      result.current.dismiss(id);
    });
    // Assert
    expect(result.current.toasts).toHaveLength(0);
  });

  it("manages several toasts independently", () => {
    // Arrange
    const { result } = renderHook(() => useGraphToast());
    // Act
    act(() => {
      result.current.addToast("success", "First");
      result.current.addToast("error", "Second");
    });
    // Assert
    expect(result.current.toasts).toHaveLength(2);
    expect(result.current.toasts[0].message).toBe("First");
    expect(result.current.toasts[1].message).toBe("Second");
  });
});
