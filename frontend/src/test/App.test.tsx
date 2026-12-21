/**
 * TDD: route guards, login flow, placeholder display.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

// Component imports
import Login from "../pages/Login";
import KmsPlaceholder from "../pages/kms/Placeholder";
import ReviewPlaceholder from "../pages/review/Placeholder";
import LearningPlaceholder from "../pages/learning/Placeholder";
import YoutubePlaceholder from "../pages/youtube/Placeholder";
import KmsManagePlaceholder from "../pages/kms/ManagePlaceholder";

function createQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
}

function renderWithProviders(ui: React.ReactElement, { initialEntries = ["/"] } = {}) {
  const queryClient = createQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

// ---------------------------------------------------------------------------
// Login page
// ---------------------------------------------------------------------------

describe("Login page", () => {
  it("renders GitHub login button", () => {
    renderWithProviders(<Login />);
    expect(screen.getByTestId("github-login-button")).toBeInTheDocument();
  });

  it("GitHub login button exists and is clickable", async () => {
    renderWithProviders(<Login />);
    const btn = screen.getByTestId("github-login-button");
    expect(btn).toBeInTheDocument();
    expect(btn).not.toBeDisabled();
  });
});

// ---------------------------------------------------------------------------
// Placeholder pages
// ---------------------------------------------------------------------------

describe("Placeholder pages", () => {
  it("KMS placeholder shows Coming soon", () => {
    renderWithProviders(<KmsPlaceholder />);
    expect(screen.getByTestId("placeholder-kms")).toBeInTheDocument();
    expect(screen.getByText(/Coming soon/)).toBeInTheDocument();
  });

  it("Review placeholder shows Coming soon", () => {
    renderWithProviders(<ReviewPlaceholder />);
    expect(screen.getByTestId("placeholder-review")).toBeInTheDocument();
    expect(screen.getByText(/Coming soon/)).toBeInTheDocument();
  });

  it("Learning placeholder shows Coming soon", () => {
    renderWithProviders(<LearningPlaceholder />);
    expect(screen.getByTestId("placeholder-learning")).toBeInTheDocument();
    expect(screen.getByText(/Curriculum Recommendations/)).toBeInTheDocument();
    expect(screen.getByText(/Coming soon/)).toBeInTheDocument();
  });

  it("Youtube placeholder shows Coming soon", () => {
    renderWithProviders(<YoutubePlaceholder />);
    expect(screen.getByTestId("placeholder-youtube")).toBeInTheDocument();
    expect(screen.getByText(/Coming soon/)).toBeInTheDocument();
  });

  it("KMS manage placeholder shows Coming soon", () => {
    renderWithProviders(<KmsManagePlaceholder />);
    expect(screen.getByTestId("placeholder-kms-manage")).toBeInTheDocument();
    expect(screen.getByText(/Coming soon/)).toBeInTheDocument();
  });
});
