/**
 * M2 static analysis and security scan page.
 * Selecting a PR from the list shows the M2 pipeline visualization + issue results.
 */

import { useEffect, useState, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { GitPullRequest, Loader2 } from "lucide-react";
import { reviewApi } from "../../lib/api";
import { useTeamContext } from "../../contexts/TeamContext";
import { M2PipelineFlow, M2StageTrace } from "../../components/M2PipelineFlow";

const PIPELINE_STAGES: M2StageTrace["key"][] = ["run_tools", "vector_search", "llm_judge", "store"];
const STAGE_MS = [1200, 800, 1500, 400]; // simulated duration of each stage

// ── Dummy data (based on the mixed_case_02 dataset) ────────────────────────────────
const DUMMY_PRS: TeamPR[] = [
  { id: "pr-1", author_login: "dev_alice", github_pr_number: 101, github_pr_url: null, status: "reviewed", submitted_at: "2024-06-01T10:00:00Z" },
];

const DUMMY_REVIEWS: Record<string, ReviewResult> = {
  "pr-1": {
    found: true, verdict: "escalate",
    comment: "Found 1 Critical security issue and 2 Major issues. Immediate fixes are required.",
    issues: [
      { severity: "Critical", file: "vulnerable.py", line: 20, message: "User-supplied 'host' is interpolated directly into a shell command via os.system, enabling command injection (e.g. '127.0.0.1; rm -rf /').", rule_id: "SEC-004", suggestion: "Use subprocess.run with a list of arguments and validate input before use." },
      { severity: "Major",    file: "vulnerable.py", line: 17, message: "User-supplied filename is joined to BASE_DIR without validation, enabling path traversal attacks (e.g. '../../etc/passwd').", rule_id: "SEC-003", suggestion: "Resolve the path and verify it starts with BASE_DIR before accessing." },
      { severity: "Major",    file: "vulnerable.py", line: 25, message: "delete_user_account does not verify whether the current user has permission to delete the target account, allowing any authenticated user to delete any account.", rule_id: "AUTH-001", suggestion: "Check that current_user_id matches target_user_id or that the user has admin privileges before deletion." },
    ],
  },
};

interface TeamPR {
  id: string;
  author_login: string;
  github_pr_number: number;
  github_pr_url: string | null;
  status: string;
  submitted_at: string;
}

interface ReviewIssue {
  severity: "Critical" | "Major" | "Minor";
  file: string | null;
  line: number | null;
  message: string;
  rule_id: string | null;
  suggestion: string | null;
}

interface ToolStatus {
  name: string;
  kind: "static" | "security";
  status: "ran" | "skipped";
  reason: string | null;
  issue_count: number;
}

interface ReviewResult {
  found: boolean;
  verdict: string | null;
  comment: string;
  issues: ReviewIssue[];
  tools?: ToolStatus[];
}

const SEVERITY_CLS: Record<ReviewIssue["severity"], string> = {
  Critical: "bg-red-50 text-red-700 border-red-200",
  Major:    "bg-yellow-50 text-yellow-700 border-yellow-200",
  Minor:    "bg-blue-50 text-blue-700 border-blue-200",
};

function formatDate(iso: string) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString();
}

const USE_DUMMY = true; // dummy mode: true=dummy data, false=real API

export default function SecurityPage() {
  const { currentTeamId, currentTeam, teamsLoading } = useTeamContext();
  const [selectedPr, setSelectedPr] = useState<TeamPR | null>(null);
  const [owner, repo] = (currentTeam?.github_repo ?? "").split("/");

  const { data: prsData, isLoading: prsLoading, isError: prsError } =
    useQuery<{ prs: TeamPR[] }>({
      queryKey: ["security-prs", currentTeamId],
      queryFn: USE_DUMMY
        ? () => Promise.resolve({ prs: DUMMY_PRS })
        : () => reviewApi.getTeamPRs(currentTeamId as string).then(r => r.data),
      enabled: USE_DUMMY || !!currentTeamId,
    });

  const prs = prsData?.prs ?? [];

  useEffect(() => { setSelectedPr(null); }, [currentTeamId]);

  const { data: review, isLoading: reviewLoading } =
    useQuery<ReviewResult>({
      queryKey: ["security-review", owner, repo, selectedPr?.id],
      queryFn: USE_DUMMY
        ? () => Promise.resolve(DUMMY_REVIEWS[selectedPr!.id] ?? { found: false, verdict: null, comment: "", issues: [] })
        : () => reviewApi.getReview(owner, repo, selectedPr!.github_pr_number).then(r => r.data),
      enabled: !!selectedPr,
    });

  const [activeTab, setActiveTab] = useState<"static" | "security">("static");
  const [pipelineStages, setPipelineStages] = useState<M2StageTrace[]>([]);
  const [pipelineRunning, setPipelineRunning] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout>[]>([]);

  // Run the pipeline animation when a PR is selected
  useEffect(() => {
    timerRef.current.forEach(clearTimeout);
    timerRef.current = [];
    if (!selectedPr) { setPipelineStages([]); setPipelineRunning(false); return; }

    setPipelineRunning(true);
    setPipelineStages(PIPELINE_STAGES.map(key => ({ key, status: "pending" as const })));

    let elapsed = 0;
    PIPELINE_STAGES.forEach((key, i) => {
      // start running
      timerRef.current.push(setTimeout(() => {
        setPipelineStages(prev => prev.map(s => s.key === key ? { ...s, status: "running" } : s));
      }, elapsed));
      elapsed += STAGE_MS[i];
      // success
      timerRef.current.push(setTimeout(() => {
        setPipelineStages(prev => prev.map(s => s.key === key ? { ...s, status: "success", ms: STAGE_MS[i] } : s));
        if (i === PIPELINE_STAGES.length - 1) setPipelineRunning(false);
      }, elapsed));
    });
  }, [selectedPr]);

  const isStatic = (i: ReviewIssue) => i.rule_id?.startsWith("SA-") || i.rule_id?.startsWith("JS-");
  const isSecurity = (i: ReviewIssue) => i.rule_id?.startsWith("SEC-") || i.rule_id?.startsWith("OWASP-");

  const m2Issues = review?.issues.filter(i => isStatic(i) || isSecurity(i)) ?? [];
  const staticList   = m2Issues.filter(isStatic);
  const securityList = m2Issues.filter(isSecurity);
  const staticIssues   = staticList.length;
  const securityIssues = securityList.length;

  const tabIssues = activeTab === "static" ? staticList : securityList;

  const kpi = {
    Critical: m2Issues.filter(i => i.severity === "Critical").length,
    Major:    m2Issues.filter(i => i.severity === "Major").length,
    Minor:    m2Issues.filter(i => i.severity === "Minor").length,
  };

  if (!USE_DUMMY && !teamsLoading && !currentTeamId) {
    return (
      <div className="max-w-6xl mx-auto px-6 py-8">
        <h1 className="text-2xl font-semibold text-notion-text mb-2">Static Analysis · Security Scan</h1>
        <p className="text-sm text-notion-text-secondary">Select a team in the sidebar first.</p>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto px-6 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold text-notion-text">Static Analysis · Security Scan</h1>
        <p className="text-sm text-notion-text-secondary mt-1">
          {currentTeam?.name ? `${currentTeam.name} · ` : ""}
          {currentTeam?.github_repo ?? ""}
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Left: PR list + info/legend */}
        <div className="lg:col-span-1 space-y-5 h-fit">
        <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
          <div className="flex items-center gap-2 px-4 py-3 border-b border-notion-border">
            <GitPullRequest size={16} className="text-notion-text-secondary" />
            <h2 className="text-sm font-medium text-notion-text">Pull Requests</h2>
          </div>

          {prsLoading ? (
            <p className="px-4 py-8 text-center text-sm text-notion-text-secondary">Loading...</p>
          ) : prsError ? (
            <p className="px-4 py-8 text-center text-sm text-red-600">Failed to load pull requests.</p>
          ) : prs.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-notion-text-secondary">
              No pull requests collected yet.<br />Connect the GitHub webhook to your team repo.
            </p>
          ) : (
            <ul className="divide-y divide-notion-border">
              {prs.map(pr => {
                const active = selectedPr?.id === pr.id;
                return (
                  <li key={pr.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedPr(pr)}
                      aria-pressed={active}
                      className={`w-full text-left px-4 py-3 transition-colors ${active ? "bg-sidebar-active" : "hover:bg-sidebar-hover"}`}
                    >
                      <div className="text-sm font-medium text-notion-text">#{pr.github_pr_number}</div>
                      <div className="text-xs text-notion-text-secondary mt-0.5">
                        @{pr.author_login} · {formatDate(pr.submitted_at)}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {/* Selected PR info */}
        {selectedPr && (
          <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-notion-border">
              <h2 className="text-sm font-medium text-notion-text">Selected PR</h2>
            </div>
            <dl className="px-4 py-3 space-y-2 text-sm">
              <div className="flex justify-between gap-2">
                <dt className="text-notion-text-secondary">Number</dt>
                <dd className="text-notion-text font-medium">#{selectedPr.github_pr_number}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-notion-text-secondary">Author</dt>
                <dd className="text-notion-text">@{selectedPr.author_login}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-notion-text-secondary">Submitted</dt>
                <dd className="text-notion-text">{formatDate(selectedPr.submitted_at)}</dd>
              </div>
              {review?.verdict && (
                <div className="flex justify-between gap-2">
                  <dt className="text-notion-text-secondary">Verdict</dt>
                  <dd className="text-notion-text font-mono text-xs">{review.verdict}</dd>
                </div>
              )}
            </dl>
            {selectedPr.github_pr_url && (
              <a
                href={selectedPr.github_pr_url}
                target="_blank"
                rel="noreferrer"
                className="block px-4 py-2.5 text-xs text-blue-600 hover:bg-sidebar-hover border-t border-notion-border"
              >
                Open PR on GitHub →
              </a>
            )}
          </div>
        )}

        {/* Legend */}
        <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
          <div className="px-4 py-3 border-b border-notion-border">
            <h2 className="text-sm font-medium text-notion-text">Legend</h2>
          </div>
          <div className="px-4 py-3 space-y-3 text-xs">
            <div>
              <p className="text-notion-text-secondary mb-1.5">Severity</p>
              <div className="flex flex-wrap gap-1.5">
                {(["Critical", "Major", "Minor"] as const).map(sev => (
                  <span key={sev} className={`px-2 py-0.5 rounded border ${SEVERITY_CLS[sev]}`}>{sev}</span>
                ))}
              </div>
            </div>
            <div>
              <p className="text-notion-text-secondary mb-1.5">Rule prefix</p>
              <ul className="space-y-1 text-notion-text">
                <li><span className="font-mono text-notion-text-secondary">SA-</span> Pylint · Radon (static)</li>
                <li><span className="font-mono text-notion-text-secondary">JS-</span> ESLint (static)</li>
                <li><span className="font-mono text-notion-text-secondary">SEC-</span> Bandit (security)</li>
                <li><span className="font-mono text-notion-text-secondary">OWASP-</span> Semgrep (security)</li>
              </ul>
            </div>
          </div>
        </div>

        {/* Scan tool status — tools actually run/skipped for this PR */}
        {selectedPr && (review?.tools?.length ?? 0) > 0 && (
          <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-notion-border">
              <h2 className="text-sm font-medium text-notion-text">Scan Tools</h2>
            </div>
            <ul className="divide-y divide-notion-border">
              {review!.tools!.map(tool => (
                <li key={tool.name} className="px-4 py-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2 min-w-0">
                      <span className={`shrink-0 w-1.5 h-1.5 rounded-full ${tool.status === "ran" ? "bg-green-500" : "bg-notion-border"}`} />
                      <span className="text-sm text-notion-text">{tool.name}</span>
                      <span className="text-[10px] uppercase tracking-wide text-notion-text-secondary">
                        {tool.kind === "static" ? "Static" : "Security"}
                      </span>
                    </span>
                    {tool.status === "ran" ? (
                      <span className="shrink-0 text-xs text-green-700">Run · {tool.issue_count} issues</span>
                    ) : (
                      <span className="shrink-0 text-xs text-notion-text-secondary">Skipped</span>
                    )}
                  </div>
                  {tool.status === "skipped" && tool.reason && (
                    <p className="text-xs text-notion-text-secondary mt-1 pl-3.5">{tool.reason}</p>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
        </div>

        {/* Right: M2 pipeline + issues */}
        <div className="lg:col-span-2 space-y-5">
          {selectedPr ? (
            <>
              <M2PipelineFlow
                found={!!review?.found}
                isLoading={pipelineRunning}
                stages={pipelineStages}
                result={!pipelineRunning && review?.found ? { staticIssues, securityIssues } : undefined}
              />

              {/* Issue table */}
              {reviewLoading ? (
                <div className="flex items-center justify-center gap-2 text-sm text-notion-text-secondary py-10">
                  <Loader2 size={15} className="animate-spin" />
                  Loading analysis results...
                </div>
              ) : !review?.found ? (
                <div className="text-center text-sm text-notion-text-secondary px-4 py-10 border border-dashed border-notion-border rounded-lg">
                  No analysis results yet.<br />
                  Issues appear here once the PR analysis completes.
                </div>
              ) : (
                <>
                  {/* Issue summary KPIs */}
                  <div className="grid grid-cols-3 gap-3">
                    {(["Critical", "Major", "Minor"] as const).map(sev => (
                      <div key={sev} className={`rounded-lg border px-4 py-3 ${SEVERITY_CLS[sev]}`}>
                        <div className="text-xs font-medium">{sev}</div>
                        <div className="text-2xl font-semibold mt-0.5 tabular-nums">{kpi[sev]}</div>
                      </div>
                    ))}
                  </div>

                  {/* Static analysis / security scan tabs */}
                  <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
                    <div className="flex border-b border-notion-border">
                      <button
                        type="button"
                        onClick={() => setActiveTab("static")}
                        aria-pressed={activeTab === "static"}
                        className={`flex-1 px-4 py-2.5 text-sm font-medium transition-colors ${
                          activeTab === "static"
                            ? "text-notion-text border-b-2 border-blue-500 -mb-px"
                            : "text-notion-text-secondary hover:bg-sidebar-hover"
                        }`}
                      >
                        Static Analysis <span className="text-xs text-notion-text-secondary">(Pylint · Radon · ESLint)</span> · {staticIssues}
                      </button>
                      <button
                        type="button"
                        onClick={() => setActiveTab("security")}
                        aria-pressed={activeTab === "security"}
                        className={`flex-1 px-4 py-2.5 text-sm font-medium transition-colors ${
                          activeTab === "security"
                            ? "text-notion-text border-b-2 border-red-500 -mb-px"
                            : "text-notion-text-secondary hover:bg-sidebar-hover"
                        }`}
                      >
                        Security Scan <span className="text-xs text-notion-text-secondary">(Bandit · Semgrep)</span> · {securityIssues}
                      </button>
                    </div>

                    {tabIssues.length === 0 ? (
                      <p className="px-4 py-6 text-center text-sm text-notion-text-secondary">
                        No {activeTab === "static" ? "static analysis" : "security scan"} issues.
                      </p>
                    ) : (
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm text-left">
                          <thead className="text-xs text-notion-text-secondary bg-notion-bg-secondary">
                            <tr>
                              <th className="px-4 py-2 font-medium">Severity</th>
                              <th className="px-4 py-2 font-medium">Location</th>
                              <th className="px-4 py-2 font-medium">Rule</th>
                              <th className="px-4 py-2 font-medium">Description · Suggestion</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-notion-border">
                            {tabIssues.map((issue, i) => (
                              <tr key={i} className="align-top">
                                <td className="px-4 py-2.5 whitespace-nowrap">
                                  <span className={`inline-block text-xs font-medium px-2 py-0.5 rounded border ${SEVERITY_CLS[issue.severity]}`}>
                                    {issue.severity}
                                  </span>
                                </td>
                                <td className="px-4 py-2.5 whitespace-nowrap font-mono text-xs text-notion-text-secondary">
                                  {issue.file ?? "(all)"}{issue.line != null ? `:${issue.line}` : ""}
                                </td>
                                <td className="px-4 py-2.5 whitespace-nowrap text-xs text-notion-text-secondary">
                                  {issue.rule_id ?? "-"}
                                </td>
                                <td className="px-4 py-2.5 text-notion-text">
                                  <p>{issue.message}</p>
                                  {issue.suggestion && (
                                    <p className="text-xs text-notion-text-secondary mt-1">💡 {issue.suggestion}</p>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </>
              )}
            </>
          ) : (
            <div className="bg-white border border-dashed border-notion-border rounded-lg px-4 py-16 text-center text-sm text-notion-text-secondary">
              Select a PR on the left to see its analysis pipeline and issues here.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
