import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { GraphLogConsole } from "@/components/GraphLogConsole";

describe("GraphLogConsole", () => {
  it("shows a green pulse indicator when connected", () => {
    // Arrange / Act
    render(<GraphLogConsole logs={[]} isConnected={true} />);
    // Assert
    expect(document.querySelector(".animate-pulse.bg-green-400")).toBeInTheDocument();
    expect(screen.queryByText("Disconnected")).not.toBeInTheDocument();
  });

  it("shows an error message when disconnected", () => {
    // Arrange / Act
    render(<GraphLogConsole logs={[]} isConnected={false} />);
    // Assert
    expect(screen.getByText("Disconnected")).toBeInTheDocument();
  });

  it("renders each item of the logs array on its own line", () => {
    // Arrange
    const logs = ["[2026-06-13] [Crawler] Crawling started", "[2026-06-13] [Extractor] Extraction done"];
    // Act
    render(<GraphLogConsole logs={logs} isConnected={true} />);
    // Assert
    expect(screen.getByText(logs[0])).toBeInTheDocument();
    expect(screen.getByText(logs[1])).toBeInTheDocument();
  });

  it("renders without errors when logs is empty", () => {
    // Arrange / Act
    render(<GraphLogConsole logs={[]} isConnected={false} />);
    // Assert
    expect(screen.getByText("Runtime Log")).toBeInTheDocument();
  });
});
