/**
 * PR code review page.
 * Left: team PR list(api-core /teams/{id}/prs) · Right: review result of the selected PR(m3 /review/...).
 * When there is no data, shows an honest empty/processing state instead of fake content.
 */

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

type StreamStatus = "waiting" | "streaming" | "done" | "error";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  ExternalLink,
  GitPullRequest,
  Loader2,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { reviewApi } from "../../lib/api";
import { useTeamContext } from "../../contexts/TeamContext";

interface TeamPR {
  id: string;
  user_id: string;
  author_login: string;
  github_pr_number: number;
  github_pr_url: string | null;
  status: string;
  submitted_at: string;
  is_lgtm: boolean;
}

type Verdict = "lgtm" | "rework" | "escalate";

interface ReviewIssue {
  severity: "Critical" | "Major" | "Minor";
  file: string | null;
  line: number | null;
  message: string;
  rule_id: string | null;
  suggestion: string | null;
  rag_context?: string | null;
}

interface TraceNode {
  node: string;
  label: string;
  ms: number;
  summary: string;
  status: "running" | "done" | "error";
}

interface ReviewResult {
  found: boolean;
  verdict: Verdict | null;
  comment: string;
  issues: ReviewIssue[];
  trace?: TraceNode[];
  ragas?: Record<string, number>;
}

const VERDICT_STYLE: Record<
  Verdict,
  { label: string; cls: string; icon: React.ReactNode }
> = {
  lgtm: {
    label: "LGTM",
    cls: "bg-green-50 text-green-700 border-green-200",
    icon: <CheckCircle2 size={14} />,
  },
  rework: {
    label: "REWORK",
    cls: "bg-yellow-50 text-yellow-700 border-yellow-200",
    icon: <AlertTriangle size={14} />,
  },
  escalate: {
    label: "ESCALATE",
    cls: "bg-red-50 text-red-700 border-red-200",
    icon: <ShieldAlert size={14} />,
  },
};

const SEVERITY_CLS: Record<ReviewIssue["severity"], string> = {
  Critical: "bg-red-50 text-red-700 border-red-200",
  Major: "bg-yellow-50 text-yellow-700 border-yellow-200",
  Minor: "bg-blue-50 text-blue-700 border-blue-200",
};

function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString();
}

function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const s = VERDICT_STYLE[verdict];
  return (
    <span
      data-testid="review-verdict"
      className={`inline-flex items-center gap-1 text-xs font-semibold px-2 py-1 rounded border ${s.cls}`}
    >
      {s.icon}
      {s.label}
    </span>
  );
}

// ── RAG pipeline trace timeline ─────────────────────────────────────────────

const PIPELINE_SKELETON_LABELS = [
  "⓪ Collect input",
  "① Extract concepts",
  "② KMS search",
  "③ Sufficiency check",
  "④ Rule verdict",
  "⑤ Generate comment",
];

function TraceTimeline({
  trace,
  showSkeleton = false,
}: {
  trace: TraceNode[];
  showSkeleton?: boolean;
}) {
  const [open, setOpen] = useState(true);

  if (!showSkeleton && trace.length === 0) return null;

  const doneCount = trace.filter((t) => t.status === "done").length;
  const total = showSkeleton && trace.length === 0 ? 6 : trace.length;

  return (
    <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
      {/* Header: click to toggle, shows the completion counter */}
      <button
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between px-4 py-2.5 border-b border-notion-border hover:bg-notion-bg-secondary transition-colors"
      >
        <h3 className="text-sm font-medium text-notion-text">
          RAG Pipeline Execution Flow
        </h3>
        <div className="flex items-center gap-2">
          <span className="text-xs text-notion-text-secondary">
            {doneCount} / {total} done
          </span>
          {open ? (
            <ChevronUp size={15} className="text-notion-text-secondary" />
          ) : (
            <ChevronDown size={15} className="text-notion-text-secondary" />
          )}
        </div>
      </button>

      {open && (
        <div className="px-4 py-3 space-y-2">
          {/* waiting state: 6 empty skeleton cards */}
          {showSkeleton && trace.length === 0
            ? PIPELINE_SKELETON_LABELS.map((label, i) => (
                <div
                  key={i}
                  className="flex items-center gap-3 px-4 py-3 rounded-lg border border-notion-border bg-notion-bg-secondary"
                >
                  <span className="flex-shrink-0 w-7 h-7 rounded-full bg-notion-border flex items-center justify-center text-xs font-bold text-notion-text-secondary">
                    {i}
                  </span>
                  <span className="text-sm text-notion-text-secondary">{label}</span>
                </div>
              ))
            : trace.map((step, i) => {
                const isRunning = step.status === "running";
                const isError = step.status === "error";
                const isDone = step.status === "done";
                const cardCls = isRunning
                  ? "bg-blue-50 border-blue-200"
                  : isError
                  ? "bg-red-50 border-red-200"
                  : "bg-white border-notion-border";
                const badgeCls = isRunning
                  ? "bg-blue-100 text-blue-700"
                  : isError
                  ? "bg-red-100 text-red-700"
                  : "bg-green-100 text-green-700";

                return (
                  <div
                    key={step.node}
                    className={`flex items-start gap-3 px-4 py-3 rounded-lg border ${cardCls}`}
                  >
                    {/* Number badge */}
                    <span
                      className={`mt-0.5 flex-shrink-0 w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${badgeCls}`}
                    >
                      {i}
                    </span>

                    {/* Label + summary */}
                    <div className="flex-1 min-w-0">
                      <span className="text-sm font-medium text-notion-text">
                        {step.label}
                      </span>
                      {step.summary && step.summary !== "Running..." && (
                        <p className="text-xs text-notion-text-secondary mt-0.5">
                          {step.summary}
                        </p>
                      )}
                    </div>

                    {/* ms + status icon */}
                    <div className="flex items-center gap-1.5 flex-shrink-0 mt-0.5">
                      {step.ms > 0 && (
                        <span className="text-[10px] text-notion-text-secondary">
                          {step.ms}ms
                        </span>
                      )}
                      {isRunning && (
                        <Loader2 size={15} className="text-blue-500 animate-spin" />
                      )}
                      {isDone && (
                        <CheckCircle2 size={15} className="text-green-500" />
                      )}
                      {isError && <XCircle size={15} className="text-red-500" />}
                    </div>
                  </div>
                );
              })}
        </div>
      )}
    </div>
  );
}

// ── RAGAS quality evaluation panel ──────────────────────────────────────────────────────

function RagasPanel({ scores }: { scores: Record<string, number> }) {
  const metrics: Array<{ key: string; label: string; color: string }> = [
    { key: "context_precision", label: "Context Precision", color: "bg-blue-500" },
    { key: "faithfulness",      label: "Faithfulness",      color: "bg-green-500" },
  ];
  const visible = metrics.filter((m) => m.key in scores);
  if (visible.length === 0) return null;

  return (
    <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
      <div className="px-4 py-2.5 border-b border-notion-border">
        <h3 className="text-sm font-medium text-notion-text">RAG Quality Evaluation (RAGAS)</h3>
      </div>
      <div className="px-4 py-3 space-y-3">
        {visible.map(({ key, label, color }) => {
          const pct = Math.round((scores[key] ?? 0) * 100);
          return (
            <div key={key}>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-notion-text-secondary">{label}</span>
                <span className="font-medium text-notion-text">{pct}%</span>
              </div>
              <div className="h-2 bg-notion-bg-secondary rounded-full overflow-hidden">
                <div
                  className={`h-full rounded-full ${color}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── issue row (expandable) ──────────────────────────────────────────────────────

function IssueRow({ issue, index }: { issue: ReviewIssue; index: number }) {
  const [expanded, setExpanded] = useState(false);
  const hasDetail = !!(issue.rag_context || issue.suggestion);

  return (
    <>
      <tr
        key={index}
        data-testid={`issue-row-${index}`}
        className={`align-top ${hasDetail ? "cursor-pointer hover:bg-notion-bg-secondary" : ""}`}
        onClick={() => hasDetail && setExpanded((v) => !v)}
      >
        <td className="px-4 py-2.5 whitespace-nowrap">
          <span
            className={`inline-block text-xs font-medium px-2 py-0.5 rounded border ${SEVERITY_CLS[issue.severity]}`}
          >
            {issue.severity}
          </span>
        </td>
        <td className="px-4 py-2.5 whitespace-nowrap font-mono text-xs text-notion-text-secondary">
          {issue.file ?? "(all)"}
          {issue.line != null ? `:${issue.line}` : ""}
        </td>
        <td className="px-4 py-2.5 whitespace-nowrap text-xs text-notion-text-secondary">
          {issue.rule_id ?? "-"}
        </td>
        <td className="px-4 py-2.5 text-notion-text">
          <div className="flex items-start gap-1">
            {hasDetail && (
              <span className="mt-0.5 flex-shrink-0 text-notion-text-secondary">
                {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              </span>
            )}
            <p className="text-sm">{issue.message}</p>
          </div>
        </td>
      </tr>

      {/* Expanded details — rule_quote(rag_context) + suggested fix */}
      {expanded && hasDetail && (
        <tr data-testid={`issue-detail-${index}`}>
          <td colSpan={4} className="px-4 pb-3 bg-notion-bg-secondary">
            <div className="space-y-2 pt-1">
              {issue.rag_context && (
                <div>
                  <p className="text-[10px] font-semibold text-notion-text-secondary uppercase tracking-wide mb-1">
                    📖 KMS rule citation
                  </p>
                  <blockquote className="border-l-2 border-yellow-400 pl-3 text-xs text-notion-text leading-relaxed whitespace-pre-wrap">
                    {issue.rag_context}
                  </blockquote>
                </div>
              )}
              {issue.suggestion && (
                <div>
                  <p className="text-[10px] font-semibold text-notion-text-secondary uppercase tracking-wide mb-1">
                    💡 Suggested fix
                  </p>
                  <p className="text-xs text-notion-text leading-relaxed">
                    {issue.suggestion}
                  </p>
                </div>
              )}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

// ── Right panel: selected PR details ─────────────────────────────────────────────────

function ReviewDetail({
  pr,
  owner,
  repo,
}: {
  pr: TeamPR;
  owner: string;
  repo: string;
}) {
  const [streamStatus, setStreamStatus] = useState<StreamStatus>("waiting");
  const [streamTrace, setStreamTrace] = useState<TraceNode[]>([]);
  const [streamResult, setStreamResult] = useState<ReviewResult | null>(null);

  useEffect(() => {
    if (!owner || !repo) return;
    setStreamStatus("waiting");
    setStreamTrace([]);
    setStreamResult(null);

    const url = `/m3-api/review/stream/${owner}/${repo}/${pr.github_pr_number}`;
    const es = new EventSource(url);

    // Events are queued and drained at 180ms intervals so nodes always
    // appear one-by-one even when the backend sends them all at once (cached result).
    const queue: Array<Record<string, unknown>> = [];
    let drainTimer: ReturnType<typeof setTimeout> | null = null;
    let hasLiveNodes = false;

    const applyEvent = (data: Record<string, unknown>) => {
      if (data.type === "node_start") {
        setStreamStatus("streaming");
        setStreamTrace((prev) => [
          ...prev,
          { node: data.node as string, label: data.label as string, ms: 0, summary: "Running...", status: "running" as const },
        ]);
      } else if (data.type === "node_done") {
        setStreamTrace((prev) =>
          prev.map((t) =>
            t.node === (data.node as string)
              ? { ...t, ms: data.ms as number, summary: data.summary as string, status: (data.ok as boolean) ? "done" as const : "error" as const }
              : t
          )
        );
      } else if (data.type === "_finish") {
        const r = data.result as Record<string, unknown>;
        const rawTrace = (r.trace as Array<Record<string, unknown>>) ?? [];
        const trace: TraceNode[] = rawTrace.map((t) => ({
          node: t.node as string,
          label: t.label as string,
          ms: t.ms as number,
          summary: t.summary as string,
          status: (t.ok as boolean) ? "done" as const : "error" as const,
        }));
        setStreamResult({
          found: true,
          verdict: r.verdict as Verdict,
          comment: (r.comment as string) ?? "",
          issues: (r.issues as ReviewIssue[]) ?? [],
          trace,
          ragas: (r.ragas as Record<string, number>) ?? {},
        });
        setStreamStatus("done");
        es.close();
      } else if (data.type === "error") {
        setStreamStatus("error");
        es.close();
      }
    };

    const drainQueue = () => {
      drainTimer = null;
      if (queue.length === 0) return;
      applyEvent(queue.shift()!);
      if (queue.length > 0) {
        drainTimer = setTimeout(drainQueue, 180);
      }
    };

    const scheduleIfNeeded = () => {
      if (drainTimer === null) {
        drainTimer = setTimeout(drainQueue, 50);
      }
    };

    es.onmessage = (e) => {
      const data = JSON.parse(e.data as string) as Record<string, unknown>;

      if (data.type === "waiting") {
        setStreamStatus("waiting");
        return;
      }
      if (data.type === "node_start") {
        hasLiveNodes = true;
        queue.push(data);
        scheduleIfNeeded();
        return;
      }
      if (data.type === "node_done") {
        queue.push(data);
        scheduleIfNeeded();
        return;
      }
      if (data.type === "done") {
        const r = data.result as Record<string, unknown>;
        const rawTrace = (r.trace as Array<Record<string, unknown>>) ?? [];
        if (!hasLiveNodes && rawTrace.length > 0) {
          // Cached: decompose trace into synthetic animated events
          for (const t of rawTrace) {
            queue.push({ type: "node_start", node: t.node, label: t.label });
            queue.push({ type: "node_done", node: t.node, label: t.label, ms: t.ms, summary: t.summary, ok: t.ok });
          }
        }
        queue.push({ type: "_finish", result: r });
        scheduleIfNeeded();
        return;
      }
      if (data.type === "error") {
        queue.push(data);
        scheduleIfNeeded();
      }
    };

    es.onerror = () => { setStreamStatus("error"); es.close(); };
    return () => {
      es.close();
      if (drainTimer !== null) clearTimeout(drainTimer);
    };
  }, [owner, repo, pr.github_pr_number]);

  return (
    <div data-testid="review-detail" className="space-y-5">
      {/* PR header — always shown regardless of state */}
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold text-notion-text">
          PR #{pr.github_pr_number}{" "}
          <span className="font-normal text-notion-text-secondary">
            · @{pr.author_login}
          </span>
        </h2>
        <div className="flex items-center gap-2">
          {streamResult?.verdict && <VerdictBadge verdict={streamResult.verdict} />}
          {pr.github_pr_url && (
            <a
              href={pr.github_pr_url}
              target="_blank"
              rel="noopener noreferrer"
              data-testid="review-github-link"
              className="inline-flex items-center gap-1 text-xs text-notion-text-secondary hover:text-notion-text"
            >
              <ExternalLink size={13} />
              View on GitHub
            </a>
          )}
        </div>
      </div>

      {/* Error banner */}
      {streamStatus === "error" && (
        <div
          data-testid="review-error"
          className="flex items-center gap-2 text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-3"
        >
          <AlertTriangle size={15} />
          Failed to load the review result. Please try again shortly.
        </div>
      )}

      {/* RAG pipeline timeline — waiting: 6 skeletons, streaming/done: real node cards */}
      {streamStatus !== "error" && (
        <TraceTimeline
          trace={streamTrace}
          showSkeleton={streamStatus === "waiting"}
        />
      )}

      {/* After analysis: divider + RAGAS + issue table + comment */}
      {streamResult && streamResult.found && (
        <>
          <hr className="border-notion-border" />
          {streamResult.ragas && Object.keys(streamResult.ragas).length > 0 && (
            <RagasPanel scores={streamResult.ragas} />
          )}
          <div className="bg-white border border-notion-border rounded-lg overflow-hidden">
            <div className="px-4 py-2.5 border-b border-notion-border">
              <h3 className="text-sm font-medium text-notion-text">
                Issues found: {streamResult.issues.length}
              </h3>
            </div>
            {streamResult.issues.length === 0 ? (
              <p className="px-4 py-6 text-center text-sm text-notion-text-secondary">
                No issues were reported.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table
                  data-testid="review-issues"
                  className="w-full text-sm text-left"
                >
                  <thead className="text-xs text-notion-text-secondary bg-notion-bg-secondary">
                    <tr>
                      <th className="px-4 py-2 font-medium">Severity</th>
                      <th className="px-4 py-2 font-medium">Location</th>
                      <th className="px-4 py-2 font-medium">Rule</th>
                      <th className="px-4 py-2 font-medium">Description · Suggestion</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-notion-border">
                    {streamResult.issues.map((issue, i) => (
                      <IssueRow key={i} issue={issue} index={i} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {streamResult.comment && (
            <div className="bg-white border border-notion-border rounded-lg">
              <div className="px-4 py-2.5 border-b border-notion-border">
                <h3 className="text-sm font-medium text-notion-text">Automated Review Comment</h3>
              </div>
              <div
                data-testid="review-comment"
                className="px-4 py-3 text-sm text-notion-text whitespace-pre-wrap leading-relaxed"
              >
                {streamResult.comment}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

// ── Page root ───────────────────────────────────────────────────────────────

export default function ReviewPage() {
  const { currentTeamId, currentTeam, teamsLoading } = useTeamContext();
  const [selectedPr, setSelectedPr] = useState<TeamPR | null>(null);

  const {
    data: prsData,
    isLoading: prsLoading,
    isError: prsError,
  } = useQuery<{ scope?: string; prs: TeamPR[] }>({
    queryKey: ["review-prs", currentTeamId],
    queryFn: () =>
      reviewApi.getTeamPRs(currentTeamId as string).then((r) => r.data),
    enabled: !!currentTeamId,
  });

  const prs: TeamPR[] = prsData?.prs ?? [];

  // Reset the selection when the team/list changes (so it never points to a PR that is gone)
  useEffect(() => {
    setSelectedPr(null);
  }, [currentTeamId]);

  const [owner, repo] = (currentTeam?.github_repo ?? "").split("/");

  if (!teamsLoading && !currentTeamId) {
    return (
      <div className="max-w-6xl mx-auto px-6 py-8" data-testid="review-page">
        <h1 className="text-2xl font-semibold text-notion-text mb-2">PR Code Review</h1>
        <p className="text-sm text-notion-text-secondary">
          Select a team in the sidebar first.
        </p>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto px-6 py-8" data-testid="review-page">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold text-notion-text">PR Code Review</h1>
        <p className="text-sm text-notion-text-secondary mt-1">
          {currentTeam?.name ? `${currentTeam.name} · ` : ""}
          {currentTeam?.github_repo ?? ""}
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Left: PR list */}
        <div className="lg:col-span-1 bg-white border border-notion-border rounded-lg overflow-hidden h-fit">
          <div className="flex items-center gap-2 px-4 py-3 border-b border-notion-border">
            <GitPullRequest size={16} className="text-notion-text-secondary" />
            <h2 className="text-sm font-medium text-notion-text">Pull Requests</h2>
          </div>

          {prsLoading ? (
            <p className="px-4 py-8 text-center text-sm text-notion-text-secondary">
              Loading...
            </p>
          ) : prsError ? (
            <p
              data-testid="review-pr-error"
              className="px-4 py-8 text-center text-sm text-red-600"
            >
              Failed to load pull requests.
            </p>
          ) : prs.length === 0 ? (
            <p
              data-testid="review-pr-empty"
              className="px-4 py-8 text-center text-sm text-notion-text-secondary"
            >
              No pull requests collected yet.
              <br />
              Connect the GitHub webhook to your team repo.
            </p>
          ) : (
            <ul className="divide-y divide-notion-border" data-testid="review-pr-list">
              {prs.map((pr) => {
                const active = selectedPr?.id === pr.id;
                return (
                  <li key={pr.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedPr(pr)}
                      data-testid={`review-pr-${pr.github_pr_number}`}
                      aria-pressed={active}
                      className={`w-full text-left px-4 py-3 transition-colors ${
                        active ? "bg-sidebar-active" : "hover:bg-sidebar-hover"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium text-notion-text">
                          #{pr.github_pr_number}
                        </span>
                        {pr.is_lgtm && (
                          <span className="text-[10px] font-medium px-1.5 py-0.5 rounded border bg-green-50 text-green-700 border-green-200">
                            LGTM
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-notion-text-secondary mt-0.5">
                        @{pr.author_login} · <span className="capitalize">{pr.status}</span>
                        {" · "}
                        {formatDate(pr.submitted_at)}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {/* Right: selected PR details */}
        <div className="lg:col-span-2">
          {selectedPr && owner && repo ? (
            <ReviewDetail pr={selectedPr} owner={owner} repo={repo} />
          ) : (
            <div
              data-testid="review-no-selection"
              className="bg-white border border-dashed border-notion-border rounded-lg px-4 py-16 text-center text-sm text-notion-text-secondary"
            >
              Select a PR on the left to see its verdict, issues and comment here.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
