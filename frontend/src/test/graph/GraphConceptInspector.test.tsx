import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";
import { GraphConceptInspector } from "@/components/GraphConceptInspector";
import type { GraphEdge, GraphNode } from "@/types/graphPipeline";

const mockNode: GraphNode = {
  id: "node-1",
  name: "SQL Injection",
  status: "COMMITTED",
  domains: ["security"],
  cwe_id: "CWE-89",
  owasp_id: "A03:2021",
  severity: "critical",
  description_ko: "SQL 삽입 공격은 악의적인 SQL 구문을 실행합니다.",
  aliases: ["SQLi"],
  infer_confidence: 0.95,
  mechanisms: [],
};

describe("GraphConceptInspector", () => {
  it("shows the 'Click a node' guide text when node is null", () => {
    // Arrange / Act
    render(
      <GraphConceptInspector
        node={null}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );
    // Assert
    expect(screen.getByText("Click a node")).toBeInTheDocument();
  });

  it("renders node info — name, CWE, OWASP, description", () => {
    // Arrange / Act
    render(
      <GraphConceptInspector
        node={mockNode}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );
    // Assert
    expect(screen.getByText("SQL Injection")).toBeInTheDocument();
    expect(screen.getByText("CWE-89")).toBeInTheDocument();
    expect(screen.getByText("A03:2021")).toBeInTheDocument();
    expect(screen.getByText(/SQL 삽입 공격/)).toBeInTheDocument();
  });

  it("renders the confidence bar with a width of infer_confidence * 100 %", () => {
    // Arrange / Act
    render(
      <GraphConceptInspector
        node={mockNode}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );
    // Assert
    expect(screen.getByText("95.0%")).toBeInTheDocument();
  });

  it("shows the Approve/Reject buttons when isDraft=true", () => {
    // Arrange / Act
    render(
      <GraphConceptInspector
        node={mockNode}
        isDraft={true}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );
    // Assert
    expect(screen.getByText("Approve")).toBeInTheDocument();
    expect(screen.getByText("Reject")).toBeInTheDocument();
  });

  it("calls onClose when the close button is clicked", async () => {
    // Arrange
    const onClose = vi.fn();
    render(
      <GraphConceptInspector
        node={mockNode}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={onClose}
      />
    );
    // Act
    await userEvent.click(screen.getByLabelText("Close"));
    // Assert
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("shows 'No code examples' when mechanisms is an empty array", () => {
    // Arrange / Act
    render(
      <GraphConceptInspector
        node={{ ...mockNode, mechanisms: [] }}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );
    // Assert
    expect(screen.getByText("No code examples")).toBeInTheDocument();
  });

  it("renders the root cause, mechanism and code example badges of a Concept node", () => {
    // Arrange
    const conceptNode: GraphNode = {
      ...mockNode,
      id: "XSS",
      name: "XSS",
      node_type: "Concept",
      root_cause: "unsanitized_input",
    };
    const allNodes: GraphNode[] = [
      conceptNode,
      {
        id: "mechanism:output_encoding",
        name: "output_encoding",
        node_type: "Mechanism",
        status: "COMMITTED",
      } as GraphNode,
      {
        id: "codeexample:output_encoding_python_3.11_django_4.2",
        name: "output_encoding_python_3.11_django_4.2",
        node_type: "CodeExample",
        status: "COMMITTED",
        lang: "python",
        framework: "django",
      } as GraphNode,
    ];
    const edges: GraphEdge[] = [
      { source: "XSS", target: "mechanism:output_encoding", type: "MITIGATED_BY" },
      {
        source: "mechanism:output_encoding",
        target: "codeexample:output_encoding_python_3.11_django_4.2",
        type: "HAS_EXAMPLE",
      },
    ];

    // Act
    render(
      <GraphConceptInspector
        node={conceptNode}
        allNodes={allNodes}
        edges={edges}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );

    // Assert
    expect(screen.getByText("unsanitized_input")).toBeInTheDocument();
    expect(screen.getByText("output_encoding")).toBeInTheDocument();
    expect(screen.getByText("python/django")).toBeInTheDocument();
  });

  it("renders a code block when a CodeExample node connected through allNodes/edges has code", () => {
    // Arrange
    const conceptNode: GraphNode = {
      ...mockNode,
      id: "XSS",
      name: "XSS",
      node_type: "Concept",
      root_cause: "unsanitized_input",
    };
    const allNodes: GraphNode[] = [
      conceptNode,
      {
        id: "mechanism:output_encoding",
        name: "output_encoding",
        node_type: "Mechanism",
        status: "COMMITTED",
      } as GraphNode,
      {
        id: "codeexample:output_encoding_python_3.11_django_4.2",
        name: "output_encoding_python_3.11_django_4.2",
        node_type: "CodeExample",
        status: "COMMITTED",
        lang: "python",
        framework: "django",
        code: "escape(user_input)",
        description: "Escape user input",
      } as GraphNode,
    ];
    const edges: GraphEdge[] = [
      { source: "XSS", target: "mechanism:output_encoding", type: "MITIGATED_BY" },
      {
        source: "mechanism:output_encoding",
        target: "codeexample:output_encoding_python_3.11_django_4.2",
        type: "HAS_EXAMPLE",
      },
    ];

    // Act
    render(
      <GraphConceptInspector
        node={conceptNode}
        allNodes={allNodes}
        edges={edges}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );

    // Assert
    expect(screen.getByText("output_encoding")).toBeInTheDocument();
    expect(screen.getByText("python/django")).toBeInTheDocument();
    expect(screen.getByText("escape(user_input)")).toBeInTheDocument();
    expect(screen.getByText("Escape user input")).toBeInTheDocument();
  });

  it("renders code blocks when mechanisms have code_examples", () => {
    // Arrange
    const nodeWithCode: GraphNode = {
      ...mockNode,
      node_type: "Concept",
      mechanisms: [
        {
          mechanism_name: "output_encoding",
          code_examples: [
            {
              lang: "python",
              lang_version: "3.11",
              framework: "django",
              code: "escape(user_input)",
              description: "Escape user input",
            },
          ],
        },
      ],
    };

    // Act
    render(
      <GraphConceptInspector
        node={nodeWithCode}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );

    // Assert
    expect(screen.getByText("output_encoding")).toBeInTheDocument();
    expect(screen.getByText("escape(user_input)")).toBeInTheDocument();
    expect(screen.getByText("python/django")).toBeInTheDocument();
    expect(screen.getByText("Escape user input")).toBeInTheDocument();
  });

  it("renders the 'NEW' badge when node.is_new=true", () => {
    // Arrange / Act
    render(
      <GraphConceptInspector
        node={{ ...mockNode, is_new: true }}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );
    // Assert
    expect(screen.getByText("NEW")).toBeInTheDocument();
  });

  it("does not show the 'NEW' badge when node.is_new=false/undefined", () => {
    // Arrange / Act
    render(
      <GraphConceptInspector
        node={mockNode}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );
    // Assert
    expect(screen.queryByText("NEW")).not.toBeInTheDocument();
  });

  it("shows a message when a Concept node has no MITIGATED_BY edge", () => {
    // Arrange
    const conceptNode: GraphNode = {
      ...mockNode,
      id: "XSS",
      name: "XSS",
      node_type: "Concept",
    };

    // Act
    render(
      <GraphConceptInspector
        node={conceptNode}
        allNodes={[conceptNode]}
        edges={[]}
        isDraft={false}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onClose={vi.fn()}
      />
    );

    // Assert
    expect(screen.getByText("No mechanisms registered")).toBeInTheDocument();
  });
});
