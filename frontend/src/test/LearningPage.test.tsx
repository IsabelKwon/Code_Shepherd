/**
 * TDD: learning page — shows the modal automatically on entry, closes with Yes/No (T9, FRONTEND_SPEC Section 1/10).
 */

// [REVIEW] the 3 lines below: afterEach/vi, m4Api and vi.mock(...) were added to the existing imports (originally only render/screen, userEvent, {describe, expect, it}, LearningPage)
import { act, render, screen } from "@testing-library/react"; // [REVIEW] act added — Slice 3 (to wrap state updates in act when resolving a delayed mock response)
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest"; // [REVIEW] added: afterEach, vi (previously only describe, expect, it)

import LearningPage from "../pages/learning/LearningPage";
import { m4Api } from "../pages/learning/lib/m4Api"; // [REVIEW] newly added — Slice 1

// [REVIEW] new block — Slice 1 (m4Api mocking)
vi.mock("../pages/learning/lib/m4Api", () => ({
  m4Api: {
    post: vi.fn().mockResolvedValue({ data: { scan_id: "default-scan", plan_ids: [] }, status: 202 }),
    get: vi.fn().mockResolvedValue({ data: { issues: [] }, status: 200 }),
  },
}));

// [REVIEW] from here ── this describe block and its 3 its are "pre-existing" (not modified in this session)
describe("LearningPage", () => {
  it("shows the start learning confirmation modal automatically on mount", () => {
    render(<LearningPage />);

    expect(screen.getByText("Would you like to start learning?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Yes" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No" })).toBeInTheDocument();
  });

  it("closes the modal when Yes is clicked", async () => {
    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(screen.queryByText("Would you like to start learning?")).not.toBeInTheDocument();
  });

  it("closes the modal when No is clicked", async () => {
    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "No" }));

    expect(screen.queryByText("Would you like to start learning?")).not.toBeInTheDocument();
  });
}); // [REVIEW] ── "pre-existing" up to here

// [REVIEW] this whole describe block is newly added — Slice 1
describe("LearningPage — start learning API integration (T9 Slice 1)", () => {
  afterEach(() => {
    vi.mocked(m4Api.post).mockClear();
    vi.mocked(m4Api.get).mockClear();
  });

  it("calls m4Api.post('/api/learn') and shows the loading state when Yes is clicked", async () => {
    // [REVIEW] Since Slice 3 made the polling result resolve immediately, with mockResolvedValue the loading text
    // is replaced by the card list too fast to observe → changed to control the timing of the post response directly
    let resolvePost!: (value: { data: { scan_id: string; plan_ids: string[] }; status: number }) => void;
    vi.mocked(m4Api.post).mockImplementation(
      () =>
        new Promise((resolve) => {
          resolvePost = resolve;
        }),
    );
    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(m4Api.post).toHaveBeenCalledWith("/api/learn", {});
    expect(screen.getByText("Generating your learning cards...")).toBeInTheDocument();

    // [REVIEW] wrapped in act so that all state updates after the response (setIssues, setLoading) are applied before the test ends
    await act(async () => {
      resolvePost({ data: { scan_id: "scan-1", plan_ids: ["p1", "p2", "p3"] }, status: 202 });
    });
  });
});

// [REVIEW] this whole describe block is newly added — Slice 3
describe("LearningPage — learning card rendering (T9 Slice 3)", () => {
  afterEach(() => {
    vi.mocked(m4Api.post).mockClear();
    vi.mocked(m4Api.get).mockClear();
  });

  it("renders a learning card per issue instead of the loading text once the polling result (issues) arrives", async () => {
    vi.mocked(m4Api.post).mockResolvedValue({
      data: { scan_id: "scan-1", plan_ids: ["p1"] },
      status: 202,
    });
    vi.mocked(m4Api.get).mockResolvedValue({
      data: {
        issues: [
          {
            id: "issue-1",
            keyword: "SQL Injection",
            severity: "high",
            plan: {
              id: "p1",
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
                before_code: null,
                after_code: 'def safe_query(keyword):\n    return "SELECT * FROM t WHERE x=%s", (keyword,)',
                explanation: "Inserting user input directly into SQL lets an attacker manipulate the query.",
                why_dangerous: "SQL Injection in the product search could expose the whole DB.",
                core_summary: "SQL Injection: handle user input only with a Parameterized Query",
                learning_recommendations: [],
              },
            },
          },
        ],
      },
      status: 200,
    });
    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(await screen.findByText(/\[SQL Injection\]/)).toBeInTheDocument();
    expect(screen.queryByText("Generating your learning cards...")).not.toBeInTheDocument();
  });
});

describe("LearningPage — no issues to learn from", () => {
  afterEach(() => {
    vi.mocked(m4Api.post).mockClear();
    vi.mocked(m4Api.get).mockClear();
  });

  it("shows a message instead of a blank page when the polled issues array is empty", async () => {
    vi.mocked(m4Api.post).mockResolvedValue({ data: { scan_id: "scan-empty", plan_ids: [] }, status: 200 });
    vi.mocked(m4Api.get).mockResolvedValue({ data: { issues: [] }, status: 200 });

    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(await screen.findByText("No issues to learn from yet")).toBeInTheDocument();
    expect(
      screen.getByText(/The PR review may still be running, or no issues were found/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Generating your learning cards...")).not.toBeInTheDocument();
  });

  it("calls /api/learn again when 'Check again' is clicked, and renders the cards if there are issues this time", async () => {
    vi.mocked(m4Api.post)
      .mockResolvedValueOnce({ data: { scan_id: "scan-empty", plan_ids: [] }, status: 200 })
      .mockResolvedValueOnce({ data: { scan_id: "scan-empty", plan_ids: ["p1"] }, status: 200 });
    vi.mocked(m4Api.get)
      .mockResolvedValueOnce({ data: { issues: [] }, status: 200 })
      .mockResolvedValueOnce({
        data: {
          issues: [
            {
              id: "issue-1",
              keyword: "SQL Injection",
              severity: "high",
              plan: {
                id: "p1",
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
                  before_code: null,
                  after_code: 'def safe_query(keyword):\n    return "SELECT * FROM t WHERE x=%s", (keyword,)',
                  explanation: "Inserting user input directly into SQL lets an attacker manipulate the query.",
                  why_dangerous: "SQL Injection in the product search could expose the whole DB.",
                  core_summary: "SQL Injection: handle user input only with a Parameterized Query",
                  learning_recommendations: [],
                },
              },
            },
          ],
        },
        status: 200,
      });

    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(await screen.findByText("No issues to learn from yet")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Check again" }));

    expect(await screen.findByText(/\[SQL Injection\]/)).toBeInTheDocument();
    expect(screen.queryByText("No issues to learn from yet")).not.toBeInTheDocument();
    const learnCalls = vi.mocked(m4Api.post).mock.calls.filter(([url]: [string]) => url === "/api/learn");
    expect(learnCalls).toHaveLength(2);
  });
});

describe("LearningPage — all cards failed to generate", () => {
  afterEach(() => {
    vi.mocked(m4Api.post).mockClear();
    vi.mocked(m4Api.get).mockClear();
  });

  it("shows the message only once, not per card, when every issue has status failed", async () => {
    vi.mocked(m4Api.post).mockResolvedValue({
      data: { scan_id: "scan-1", plan_ids: ["p1", "p2", "p3"] },
      status: 202,
    });
    vi.mocked(m4Api.get).mockResolvedValue({
      data: {
        issues: [
          {
            id: "issue-1",
            keyword: "A",
            severity: "high",
            plan: {
              id: "p1",
              status: "failed",
              llm_fallback: false,
              error_message: "err1",
              card_content: null,
              ragas_reason: null,
              attempt_count: 3,
            },
          },
          {
            id: "issue-2",
            keyword: "B",
            severity: "medium",
            plan: {
              id: "p2",
              status: "failed",
              llm_fallback: false,
              error_message: "err2",
              card_content: null,
              ragas_reason: null,
              attempt_count: 3,
            },
          },
          {
            id: "issue-3",
            keyword: "C",
            severity: "low",
            plan: {
              id: "p3",
              status: "failed",
              llm_fallback: false,
              error_message: "err3",
              card_content: null,
              ragas_reason: null,
              attempt_count: 3,
            },
          },
        ],
      },
      status: 200,
    });

    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(await screen.findByText("Something went wrong while generating the cards")).toBeInTheDocument();
    expect(screen.getAllByText("Something went wrong while generating the cards")).toHaveLength(1);
  });
});

describe("LearningPage — start learning failure (FRONTEND_SPEC Section 8)", () => {
  afterEach(() => {
    vi.mocked(m4Api.post).mockClear();
    vi.mocked(m4Api.get).mockClear();
  });

  it("shows the 'no PR' message and hides the loading text when POST /api/learn returns 404", async () => {
    vi.mocked(m4Api.post).mockRejectedValueOnce({ isAxiosError: true, response: { status: 404 } });
    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(await screen.findByText(/No PRs submitted yet/)).toBeInTheDocument();
    expect(screen.getByText(/When you submit a PR, a code review runs automatically/)).toBeInTheDocument();
    expect(screen.queryByText("Generating your learning cards...")).not.toBeInTheDocument();
  });

  it("shows a generic error and hides the loading text when POST /api/learn fails with an error other than 404 (network etc.)", async () => {
    vi.mocked(m4Api.post).mockRejectedValueOnce(new Error("Network Error"));
    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "Yes" }));

    expect(await screen.findByText("Something went wrong while loading your learning cards")).toBeInTheDocument();
    expect(screen.getByText("Please try again shortly")).toBeInTheDocument();
    expect(screen.queryByText("Generating your learning cards...")).not.toBeInTheDocument();
  });
});

describe("LearningPage — learning postponed (blank page after clicking No, FRONTEND_SPEC Section 1)", () => {
  it("closes the modal and shows the learning postponed message instead of a blank page when No is clicked", async () => {
    const user = userEvent.setup();
    render(<LearningPage />);

    await user.click(screen.getByRole("button", { name: "No" }));

    expect(screen.getByText("You can start learning whenever you feel ready")).toBeInTheDocument();
    expect(screen.getByText("Refresh the page to see this prompt again at any time")).toBeInTheDocument();
  });
});
