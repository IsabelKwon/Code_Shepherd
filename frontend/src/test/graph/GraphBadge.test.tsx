import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { DomainBadge, ActionBadge, NewTagBadge } from "@/components/GraphBadge";

describe("DomainBadge", () => {
  it("applies the teal badge class to the security domain", () => {
    // Arrange / Act
    render(<DomainBadge domain="security" />);
    // Assert
    const badge = screen.getByText("security");
    expect(badge).toHaveClass("bg-teal-100", "text-teal-800");
  });

  it("applies the orange badge class to the performance domain", () => {
    // Arrange / Act
    render(<DomainBadge domain="performance" />);
    // Assert
    const badge = screen.getByText("performance");
    expect(badge).toHaveClass("bg-orange-100", "text-orange-800");
  });

  it("applies the larger padding class at md size", () => {
    // Arrange / Act
    render(<DomainBadge domain="both" size="md" />);
    // Assert
    const badge = screen.getByText("both");
    expect(badge).toHaveClass("px-2.5", "py-1");
  });
});

describe("ActionBadge", () => {
  it("shows the confidence percentage for the NEW action", () => {
    // Arrange / Act
    render(<ActionBadge action="NEW" confidence={0.923} />);
    // Assert
    expect(screen.getByText("NEW (92.3%)")).toBeInTheDocument();
  });

  it("shows the target concept name for the MERGE action", () => {
    // Arrange / Act
    render(<ActionBadge action="MERGE" target="SQL Injection" />);
    // Assert
    expect(screen.getByText("MERGE → SQL Injection")).toBeInTheDocument();
  });

  it("shows the related concept name for the RELATED_TO action", () => {
    // Arrange / Act
    render(<ActionBadge action="RELATED_TO" target="XSS" />);
    // Assert
    expect(screen.getByText("RELATED_TO XSS")).toBeInTheDocument();
  });
});

describe("NewTagBadge", () => {
  it("renders the 'NEW' text and the orange badge class", () => {
    // Arrange / Act
    render(<NewTagBadge />);
    // Assert
    const badge = screen.getByText("NEW");
    expect(badge).toHaveClass("bg-orange-100", "text-orange-700");
  });
});
