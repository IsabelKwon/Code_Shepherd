/**
 * MSW handlers — API mocking.
 */

import { http, HttpResponse } from "msw";

const BASE = "/api";
const M3_BASE = "/m3-api";

const MOCK_TEAM_ID = "11111111-1111-1111-1111-111111111111";
const MOCK_TEAM_ID_2 = "22222222-2222-2222-2222-222222222222";

export const handlers = [
  http.get(`${BASE}/auth/me`, () =>
    HttpResponse.json({
      id: "1",
      login: "testuser",
      name: "Test User",
      avatar_url: null,
      created_at: "2026-01-01T00:00:00Z",
    })
  ),
  http.post(`${BASE}/auth/logout`, () =>
    HttpResponse.json({ detail: "Logged out successfully" })
  ),

  http.get(`${BASE}/teams`, () =>
    HttpResponse.json([
      {
        id: MOCK_TEAM_ID,
        name: "Alpha Team",
        github_repo: "alpha-org/alpha-repo",
        created_at: "2026-01-01T00:00:00Z",
      },
    ])
  ),
  http.post(`${BASE}/teams`, async ({ request }) => {
    const body = (await request.json()) as { name: string; github_repo: string };
    return HttpResponse.json(
      {
        id: MOCK_TEAM_ID_2,
        name: body.name,
        github_repo: body.github_repo,
        created_at: new Date().toISOString(),
      },
      { status: 201 }
    );
  }),
  http.get(`${BASE}/teams/:id/members`, () =>
    HttpResponse.json([
      {
        id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        user_id: "1",
        role: "lead",
        joined_at: "2026-01-01T00:00:00Z",
        login: "testuser",
        name: "Test User",
        avatar_url: null,
      },
    ])
  ),
  http.get(`${BASE}/invitations`, () => HttpResponse.json([])),
  http.post(`${BASE}/invitations/:id/accept`, () =>
    HttpResponse.json({
      invitation_id: "inv-1",
      team_id: MOCK_TEAM_ID,
      member: {
        id: "mem-2",
        user_id: "1",
        role: "member",
        login: "testuser",
        name: "Test User",
        avatar_url: null,
      },
    })
  ),
  http.post(`${BASE}/invitations/:id/decline`, () =>
    HttpResponse.json({
      id: "inv-1",
      team_id: MOCK_TEAM_ID,
      team_name: "Alpha Team",
      status: "declined",
      created_at: "2026-01-01T00:00:00Z",
    })
  ),
  http.post(`${BASE}/teams/:id/invitations`, () =>
    HttpResponse.json(
      {
        id: "inv-new",
        team_id: MOCK_TEAM_ID,
        team_name: "Alpha Team",
        status: "pending",
        created_at: new Date().toISOString(),
      },
      { status: 201 }
    )
  ),
  http.get(`${BASE}/teams/:id/prs`, ({ params }) => {
    return HttpResponse.json({
      team_id: params.id,
      scope: "team",
      prs: [
        {
          id: "pr-1",
          user_id: "1",
          author_login: "testuser",
          github_pr_number: 42,
          github_pr_url: "https://github.com/alpha-org/alpha-repo/pull/42",
          status: "open",
          submitted_at: "2026-01-01T00:00:00Z",
          is_lgtm: false,
        },
      ],
    });
  }),

  // Fetch an m3 review result (SESSION 5) — GET /m3-api/review/{owner}/{repo}/{pr}
  http.get(`${M3_BASE}/review/:owner/:repo/:pr`, ({ params }) => {
    return HttpResponse.json({
      owner: params.owner,
      repo: params.repo,
      pr_number: Number(params.pr),
      found: true,
      verdict: "rework",
      comment:
        "## 🤖 Automated review (rework)\n\nTest coverage is low and there is an N+1 query.",
      issues: [
        {
          severity: "Major",
          file: "src/payment.py",
          line: 8,
          message: "N+1 query: the DB is called repeatedly inside a loop.",
          rule_id: "PERF-002",
          suggestion: "Use joinedload()/selectinload() to query outside the loop.",
        },
        {
          severity: "Minor",
          file: "src/payment.py",
          line: 21,
          message: "O(n^2) time complexity: doubly nested loop.",
          rule_id: "PERF-001",
          suggestion: "Use a hash map to reduce the complexity.",
        },
      ],
    });
  }),

  http.get(`${BASE}/users`, ({ request }) => {
    const url = new URL(request.url);
    const search = url.searchParams.get("search") ?? "";
    const users = [
      { id: "1", login: "alice", name: "Alice", avatar_url: null },
      { id: "2", login: "bob", name: "Bob", avatar_url: null },
    ].filter(
      (u) =>
        u.login.includes(search) ||
        (u.name?.toLowerCase().includes(search.toLowerCase()) ?? false)
    );
    return HttpResponse.json(users);
  }),
];

export const leadHandlers = [
  http.get(`${BASE}/teams/:id/prs`, () =>
    HttpResponse.json({ scope: "team", prs: [] })
  ),
];

export const memberHandlers = [
  http.get(`${BASE}/teams/:id/prs`, () =>
    HttpResponse.json({ scope: "self", prs: [] })
  ),
];

const M6_BASE = "/m6-api";

export const m6Handlers = [
  http.post(`${M6_BASE}/documents/check-duplicate`, () =>
    HttpResponse.json({ is_duplicate: false, doc_id: "doc-123" })
  ),
  http.post(`${M6_BASE}/pipeline/trigger`, () =>
    HttpResponse.json({ session_id: "sess-123", message: "started" }, { status: 202 })
  ),
  http.get(`${M6_BASE}/staging/:sessionId`, () =>
    HttpResponse.json({ items: [] })
  ),
  http.get(`${M6_BASE}/staging/:sessionId/diff`, () =>
    HttpResponse.json({ draft: 0, approved: 0, committed: 0 })
  ),
  http.post(`${M6_BASE}/staging/:sessionId/approve`, () =>
    HttpResponse.json({ ok: true })
  ),
  http.post(`${M6_BASE}/staging/:sessionId/reject`, () =>
    HttpResponse.json({ ok: true })
  ),
  http.post(`${M6_BASE}/staging/:sessionId/commit`, () =>
    HttpResponse.json({ ok: true })
  ),
  http.post(`${M6_BASE}/staging/:id/approve`, () =>
    HttpResponse.json({ ok: true })
  ),
  http.post(`${M6_BASE}/staging/:id/reject`, () =>
    HttpResponse.json({ ok: true })
  ),
  http.get(`${M6_BASE}/graph/topology`, () =>
    HttpResponse.json({
      nodes: [
        { id: "domain:security", name: "security", node_type: "Domain", layer: "L1", status: "COMMITTED" },
        {
          id: "XSS",
          name: "XSS",
          node_type: "Concept",
          layer: "L2",
          status: "COMMITTED",
          domains: ["security"],
          cwe_id: "CWE-79",
          owasp_id: "A03:2021",
          severity: "high",
          description_ko: "설명",
          aliases: ["Cross-Site Scripting"],
          root_cause: "unsanitized_input",
        },
        { id: "mechanism:output_encoding", name: "output_encoding", node_type: "Mechanism", layer: "L3", status: "COMMITTED" },
        { id: "rootcause:unsanitized_input", name: "unsanitized_input", node_type: "RootCause", layer: "L3", status: "COMMITTED" },
        { id: "component:template_rendering_layer", name: "template_rendering_layer", node_type: "Component", layer: "L3", status: "COMMITTED" },
        {
          id: "codeexample:output_encoding_python_3.11_django_4.2",
          name: "output_encoding_python_3.11_django_4.2",
          node_type: "CodeExample",
          layer: "L4",
          status: "COMMITTED",
          lang: "python",
          lang_version: "3.11",
          framework: "django",
          framework_version: "4.2",
        },
      ],
      edges: [
        { source: "domain:security", target: "XSS", type: "BELONGS_TO" },
        { source: "XSS", target: "mechanism:output_encoding", type: "MITIGATED_BY" },
        { source: "XSS", target: "rootcause:unsanitized_input", type: "CAUSED_BY" },
        { source: "XSS", target: "component:template_rendering_layer", type: "AFFECTS" },
        { source: "mechanism:output_encoding", target: "codeexample:output_encoding_python_3.11_django_4.2", type: "HAS_EXAMPLE" },
      ],
    })
  ),
  http.post(`${M6_BASE}/documents/metadata/learn`, () =>
    HttpResponse.json({ ok: true })
  ),
];
