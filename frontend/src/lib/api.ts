/**
 * API client — attaches the JWT automatically, handles 401 (redirects to the login page).
 */

import axios from "axios";

const BASE_URL = import.meta.env.VITE_API_URL ?? "/api";

export const apiClient = axios.create({
  baseURL: BASE_URL,
  headers: { "Content-Type": "application/json" },
});

// Request interceptor — attach the access token from localStorage
apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Client for m3 review results — m3 runs on a separate port (8004). Locally it is reached through the vite proxy '/m3-api'.
// (Separate from api-core (/api). m3 /review needs no authentication, but the token is attached if present.)
const M3_BASE_URL = import.meta.env.VITE_M3_API_URL ?? "/m3-api";

export const m3Client = axios.create({
  baseURL: M3_BASE_URL,
  headers: { "Content-Type": "application/json" },
});

m3Client.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Response interceptor — on 401, remove the token and go to the login page
apiClient.interceptors.response.use(
  (res) => res,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem("access_token");
      localStorage.removeItem("refresh_token");
      window.location.href = "/login";
    }
    return Promise.reject(error);
  }
);

// ── Auth ──────────────────────────────────────────────────────────────────

export const authApi = {
  getAuthorizeUrl: () => `${BASE_URL}/auth/authorize`,
  exchangeCallback: (code: string) =>
    apiClient.get("/auth/callback", { params: { code } }),
  getMe: () => apiClient.get("/auth/me"),
  logout: () => apiClient.post("/auth/logout"),
  refresh: (refreshToken: string) =>
    apiClient.post("/auth/refresh", { refresh_token: refreshToken }),
};

// ── Users ─────────────────────────────────────────────────────────────────

export const usersApi = {
  search: (query: string) => apiClient.get(`/users?search=${encodeURIComponent(query)}`),
};

// ── Teams ─────────────────────────────────────────────────────────────────

export const teamsApi = {
  list: () => apiClient.get("/teams"),
  create: (name: string, github_repo: string) =>
    apiClient.post("/teams", { name, github_repo }),
  update: (
    id: string,
    data: { name?: string; github_repo?: string }
  ) => apiClient.patch(`/teams/${id}`, data),
  delete: (id: string) => apiClient.delete(`/teams/${id}`),
  getMembers: (id: string) => apiClient.get(`/teams/${id}/members`),
  createInvitation: (
    teamId: string,
    data: { user_id?: string; github_id?: string }
  ) => apiClient.post(`/teams/${teamId}/invitations`, data),
  removeMember: (teamId: string, userId: string) =>
    apiClient.delete(`/teams/${teamId}/members/${userId}`),
  updateMemberRole: (teamId: string, userId: string, role: string) =>
    apiClient.patch(`/teams/${teamId}/members/${userId}`, { role }),
  getPRs: (teamId: string) => apiClient.get(`/teams/${teamId}/prs`),
  approvePR: (prId: string) => apiClient.post(`/prs/${prId}/approve`),
};

export const invitationsApi = {
  listMine: () => apiClient.get("/invitations"),
  accept: (id: string) => apiClient.post(`/invitations/${id}/accept`),
  decline: (id: string) => apiClient.post(`/invitations/${id}/decline`),
};

// ── PR reviews (SESSION 5) ──────────────────────────────────────────────────────
// The PR list comes from api-core (/api), review details from m3 (/m3-api). Reuses the existing fetch wrapper pattern.

export const reviewApi = {
  // A team's PR list — api-core GET /teams/{teamId}/prs → { scope, prs: [...] }
  getTeamPRs: (teamId: string) => apiClient.get(`/teams/${teamId}/prs`),
  // PR review result — m3 GET /review/{owner}/{repo}/{pr_number}
  //   → { found, verdict, comment, issues: [{severity,file,line,message,rule_id,suggestion}] }
  getReview: (owner: string, repo: string, prNumber: number | string) =>
    m3Client.get(`/review/${owner}/${repo}/${prNumber}`),
};
