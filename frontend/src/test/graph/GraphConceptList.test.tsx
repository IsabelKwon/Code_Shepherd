import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";
import { GraphConceptList } from "@/components/GraphConceptList";
import type { GraphNode } from "@/types/graphPipeline";

const nodes: GraphNode[] = [
  {
    id: "XSS",
    name: "XSS",
    node_type: "Concept",
    status: "COMMITTED",
    domains: ["security"],
  } as GraphNode,
  {
    id: "SlowQuery",
    name: "SlowQuery",
    node_type: "Concept",
    status: "COMMITTED",
    domains: ["performance"],
  } as GraphNode,
  {
    id: "mechanism:output_encoding",
    name: "output_encoding",
    node_type: "Mechanism",
    status: "COMMITTED",
  } as GraphNode,
];

describe("GraphConceptList", () => {
  it("lists only Concept nodes", () => {
    // Arrange / Act
    render(
      <GraphConceptList
        nodes={nodes}
        selectedDomain="all"
        selectedConceptId={null}
        onSelect={vi.fn()}
      />
    );

    // Assert
    expect(screen.getByRole("button", { name: "XSS" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "SlowQuery" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "output_encoding" })).not.toBeInTheDocument();
  });

  it("filters the list by the selected domain", () => {
    // Arrange / Act
    render(
      <GraphConceptList
        nodes={nodes}
        selectedDomain="performance"
        selectedConceptId={null}
        onSelect={vi.fn()}
      />
    );

    // Assert
    expect(screen.getByRole("button", { name: "SlowQuery" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "XSS" })).not.toBeInTheDocument();
  });

  it("calls onSelect with the node id when an item is clicked", async () => {
    // Arrange
    const onSelect = vi.fn();
    render(
      <GraphConceptList
        nodes={nodes}
        selectedDomain="all"
        selectedConceptId={null}
        onSelect={onSelect}
      />
    );

    // Act
    await userEvent.click(screen.getByRole("button", { name: "XSS" }));

    // Assert
    expect(onSelect).toHaveBeenCalledWith("XSS");
  });

  it("shows a message when no concept matches", () => {
    // Arrange / Act
    render(
      <GraphConceptList
        nodes={[]}
        selectedDomain="all"
        selectedConceptId={null}
        onSelect={vi.fn()}
      />
    );

    // Assert
    expect(screen.getByText("No concepts")).toBeInTheDocument();
  });
});
