import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { GraphStatusDot } from "@/components/GraphStatusDot";

describe("GraphStatusDot", () => {
  it("renders a gray dot for PENDING", () => {
    // Arrange
    // Act
    render(<GraphStatusDot status="PENDING" />);
    // Assert
    const dot = document.querySelector(".rounded-full");
    expect(dot).toHaveClass("bg-gray-300");
    expect(dot).not.toHaveClass("animate-pulse");
  });

  it("renders a blue dot with animate-pulse for RUNNING", () => {
    // Arrange
    // Act
    render(<GraphStatusDot status="RUNNING" />);
    // Assert
    const dot = document.querySelector(".rounded-full");
    expect(dot).toHaveClass("bg-blue-500");
    expect(dot).toHaveClass("animate-pulse");
  });

  it("renders a green dot for DONE", () => {
    // Arrange
    // Act
    render(<GraphStatusDot status="DONE" />);
    // Assert
    const dot = document.querySelector(".rounded-full");
    expect(dot).toHaveClass("bg-green-500");
  });

  it("renders a red dot for FAILED", () => {
    // Arrange
    // Act
    render(<GraphStatusDot status="FAILED" />);
    // Assert
    const dot = document.querySelector(".rounded-full");
    expect(dot).toHaveClass("bg-red-500");
  });

  it("shows the label text instead of the icon when there is a label prop", () => {
    // Arrange
    const label = "In progress";
    // Act
    render(<GraphStatusDot status="RUNNING" label={label} />);
    // Assert
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});
