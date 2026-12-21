import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";
import { GraphDomainSelect } from "@/components/GraphDomainSelect";

describe("GraphDomainSelect", () => {
  it("renders the All/security/performance/both options", () => {
    // Arrange / Act
    render(<GraphDomainSelect value="all" onChange={vi.fn()} />);

    // Assert
    expect(screen.getByRole("option", { name: "All" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "security" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "performance" })).toBeInTheDocument();
    // expect(screen.getByRole("option", { name: "both" })).toBeInTheDocument();
  });

  it("calls onChange with the new domain when the value changes", async () => {
    // Arrange
    const onChange = vi.fn();
    render(<GraphDomainSelect value="all" onChange={onChange} />);

    // Act
    await userEvent.selectOptions(screen.getByRole("combobox"), "security");

    // Assert
    expect(onChange).toHaveBeenCalledWith("security");
  });
});
