/**
 * TDD: LearningCard — renders a completed learning card + marks it complete automatically (T9 Slice 3, FRONTEND_SPEC Section 4/5/6-1).
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import LearningCard from "../pages/learning/components/LearningCard";
import type { IssueWithPlan } from "../pages/learning/hooks/useLearningApi";
import { m4Api } from "../pages/learning/lib/m4Api";

vi.mock("../pages/learning/lib/m4Api", () => ({
  m4Api: { post: vi.fn().mockResolvedValue({ data: { id: "plan-1", completed_at: "2026-06-07T00:00:00Z" } }) },
}));

const COMPLETED_ISSUE: IssueWithPlan = {
  id: "issue-1",
  keyword: "SQL Injection",
  severity: "high",
  plan: {
    id: "plan-1",
    status: "completed",
    llm_fallback: false,
    error_message: null,
    ragas_reason: null,
    attempt_count: 1,
    card_content: {
      header: {
        keyword: "SQL Injection",
        name_of_function: "search_products",
        sub_category: "input validation",
        language: "Python",
        framework: "FastAPI",
        framework_version: "0.104.0",
        depth: "deep",
      },
      before_code: "def vulnerable_query(keyword):\n    return f\"SELECT * FROM t WHERE x='{keyword}'\"",
      after_code: 'def safe_query(keyword):\n    return "SELECT * FROM t WHERE x=%s", (keyword,)',
      explanation: "Inserting user input directly into SQL lets an attacker manipulate the query.",
      why_dangerous: "SQL Injection in the product search could expose the whole DB.",
      core_summary: "SQL Injection: handle user input only with a Parameterized Query",
      learning_recommendations: [
        { title: "Parameterized Query pattern", description: "Writing safe queries with FastAPI + SQLAlchemy" },
      ],
    },
  },
};

describe("LearningCard", () => {
  afterEach(() => {
    vi.mocked(m4Api.post).mockClear();
  });

  it("shows the key content of a completed card (header, before/after code, explanation, core summary)", async () => {
    const user = userEvent.setup();
    render(<LearningCard issue={COMPLETED_ISSUE} />);

    expect(screen.getByText(/\[SQL Injection\]/)).toBeInTheDocument();
    expect(screen.queryByText(/vulnerable_query/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button"));

    expect(screen.getByText(/vulnerable_query/)).toBeInTheDocument();
    expect(screen.getByText(/safe_query/)).toBeInTheDocument();
    expect(screen.getByText(/Inserting user input directly into SQL/)).toBeInTheDocument();
    expect(screen.getByText(/only with a Parameterized Query/)).toBeInTheDocument();
  });

  it("automatically calls POST /api/complete { plan_id } once on mount (D11, idempotent)", () => {
    render(<LearningCard issue={COMPLETED_ISSUE} />);

    expect(m4Api.post).toHaveBeenCalledWith("/api/complete", { plan_id: "plan-1" });
    expect(m4Api.post).toHaveBeenCalledTimes(1);
  });

  it("hides the Before panel and shows only the After code when before_code is null", async () => {
    const user = userEvent.setup();
    const issueWithoutBeforeCode: IssueWithPlan = {
      ...COMPLETED_ISSUE,
      plan: {
        ...COMPLETED_ISSUE.plan,
        card_content: {
          ...COMPLETED_ISSUE.plan.card_content!,
          before_code: null,
        },
      },
    };

    render(<LearningCard issue={issueWithoutBeforeCode} />);
    await user.click(screen.getByRole("button"));

    expect(screen.queryByText("Before (problem code)")).not.toBeInTheDocument();
    expect(screen.queryByText(/vulnerable_query/)).not.toBeInTheDocument();
    expect(screen.getByText("After (fixed code)")).toBeInTheDocument();
    expect(screen.getByText(/safe_query/)).toBeInTheDocument();
  });

  it("shows only the language, with no leftover separator, when there is no framework info", () => {
    const noFrameworkIssue: IssueWithPlan = {
      ...COMPLETED_ISSUE,
      plan: {
        ...COMPLETED_ISSUE.plan,
        card_content: {
          ...COMPLETED_ISSUE.plan.card_content!,
          header: { ...COMPLETED_ISSUE.plan.card_content!.header, framework: "", framework_version: "" },
        },
      },
    };

    render(<LearningCard issue={noFrameworkIssue} />);

    const metaLine = screen.getByText("Python");
    expect(metaLine).toBeInTheDocument();
    expect(metaLine.textContent).toBe("Python");
  });

  it("shows the not-based-on-internal-documents label when llm_fallback is true", () => {
    const fallbackIssue: IssueWithPlan = {
      ...COMPLETED_ISSUE,
      plan: { ...COMPLETED_ISSUE.plan, llm_fallback: true },
    };

    render(<LearningCard issue={fallbackIssue} />);

    expect(screen.getByText(/Not based on internal documents/)).toBeInTheDocument();
  });

  it.each(["pending", "running"] as const)("shows a loading spinner and does not render the card body when status is %s", (status) => {
    const inProgressIssue: IssueWithPlan = {
      ...COMPLETED_ISSUE,
      plan: { ...COMPLETED_ISSUE.plan, status, card_content: null },
    };

    render(<LearningCard issue={inProgressIssue} />);

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.queryByText(/only with a Parameterized Query/)).not.toBeInTheDocument();
    expect(m4Api.post).not.toHaveBeenCalled();
  });

  it("shows a friendly message and does not expose the raw error_message when status is failed", () => {
    const failedIssue: IssueWithPlan = {
      ...COMPLETED_ISSUE,
      plan: {
        ...COMPLETED_ISSUE.plan,
        status: "failed",
        card_content: null,
        error_message: "Gemini API error: 429 rate limit exceeded",
      },
    };

    render(<LearningCard issue={failedIssue} />);

    expect(screen.getByText("Something went wrong while generating the cards")).toBeInTheDocument();
    expect(screen.queryByText(/rate limit/)).not.toBeInTheDocument();
    expect(m4Api.post).not.toHaveBeenCalled();
  });
});
