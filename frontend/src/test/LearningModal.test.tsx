/**
 * TDD: start learning popup modal — show/hide, Yes/No callbacks (T9, FRONTEND_SPEC Section 1/10).
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import LearningModal from "../pages/learning/components/LearningModal";

describe("LearningModal", () => {
  it("shows the prompt and the Yes/No buttons when open is true", () => {
    render(<LearningModal open onConfirm={vi.fn()} onCancel={vi.fn()} />);

    expect(screen.getByText("Would you like to start learning?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Yes" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No" })).toBeInTheDocument();
  });

  it("renders nothing when open is false", () => {
    render(<LearningModal open={false} onConfirm={vi.fn()} onCancel={vi.fn()} />);

    expect(screen.queryByText("Would you like to start learning?")).not.toBeInTheDocument();
  });

  it("calls only onConfirm, once, when Yes is clicked", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(<LearningModal open onConfirm={onConfirm} onCancel={onCancel} />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("calls only onCancel, once, when No is clicked", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(<LearningModal open onConfirm={onConfirm} onCancel={onCancel} />);

    await user.click(screen.getByRole("button", { name: "No" }));

    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
