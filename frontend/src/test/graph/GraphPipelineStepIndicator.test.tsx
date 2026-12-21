import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { GraphPipelineStepIndicator } from "@/components/GraphPipelineStepIndicator";
import type { StepStatuses } from "@/types/graphPipeline";

describe("GraphPipelineStepIndicator", () => {
  it("renders all 5 step names", () => {
    // Arrange
    const statuses: Partial<StepStatuses> = {};
    // Act
    render(<GraphPipelineStepIndicator statuses={statuses} />);
    // Assert
    expect(screen.getByText("Input")).toBeInTheDocument();
    expect(screen.getByText("Crawler")).toBeInTheDocument();
    expect(screen.getByText("Extractor")).toBeInTheDocument();
    expect(screen.getByText("Writer")).toBeInTheDocument();
    expect(screen.getByText("Resolver")).toBeInTheDocument();
  });

  it("applies a blue highlight background to the RUNNING step", () => {
    // Arrange
    const statuses: Partial<StepStatuses> = { Crawler: "RUNNING" };
    // Act
    render(<GraphPipelineStepIndicator statuses={statuses} />);
    // Assert
    const crawlerItem = screen.getByText("Crawler").closest("li");
    expect(crawlerItem).toHaveClass("bg-blue-50");
  });

  it("shows steps without statuses as PENDING by default", () => {
    // Arrange
    const statuses: Partial<StepStatuses> = { Input: "DONE" };
    // Act
    render(<GraphPipelineStepIndicator statuses={statuses} />);
    // Assert — Crawler has no status, should render PENDING dot (gray)
    const dots = document.querySelectorAll(".rounded-full");
    // Input dot should be green (DONE)
    expect(dots[0]).toHaveClass("bg-green-500");
    // Crawler dot should be gray (PENDING)
    expect(dots[1]).toHaveClass("bg-gray-300");
  });

  it("shows Resolver before Writer (Resolver completes in the Extract stage before HITL approval; Writer runs only after HITL approval)", () => {
    // Arrange
    const statuses: Partial<StepStatuses> = {};
    // Act
    render(<GraphPipelineStepIndicator statuses={statuses} />);
    // Assert
    const items = screen.getAllByRole("listitem");
    const labels = items.map((li) => li.querySelector("p")?.textContent);
    const resolverIndex = labels.indexOf("Resolver");
    const writerIndex = labels.indexOf("Writer");
    expect(resolverIndex).toBeGreaterThanOrEqual(0);
    expect(writerIndex).toBeGreaterThanOrEqual(0);
    expect(resolverIndex).toBeLessThan(writerIndex);
  });
});
