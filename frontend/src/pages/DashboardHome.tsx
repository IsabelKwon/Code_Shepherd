/**
 * Dashboard home — aware of role and active team + PR list.
 */

import { useQuery } from "@tanstack/react-query";
import { teamsApi } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useTeamContext } from "../contexts/TeamContext";
import { ExternalLink, GitPullRequest } from "lucide-react";
import { Link } from "react-router-dom";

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

function PRCard({ title, count, label }: { title: string; count: number; label: string }) {
  return (
    <div className="bg-white border border-notion-border rounded-lg p-4">
      <p className="text-sm text-notion-text-secondary">{title}</p>
      <p className="text-2xl font-semibold text-notion-text mt-1">{count}</p>
      <p className="text-xs text-notion-text-secondary mt-1">{label}</p>
    </div>
  );
}

export default function DashboardHome() {
  const { user } = useAuth();
  const { currentTeamId, currentTeam, role, teamsLoading } = useTeamContext();

  const { data: prsData } = useQuery({
    queryKey: ["prs", currentTeamId],
    queryFn: () =>
      currentTeamId
        ? teamsApi.getPRs(currentTeamId).then((r) => r.data)
        : null,
    enabled: !!currentTeamId,
  });

  const isLead = role === "lead" || prsData?.scope === "team";
  const prs: TeamPR[] = prsData?.prs ?? [];
  const openCount = prs.filter((p) => p.status === "open").length;

  if (!teamsLoading && !currentTeamId) {
    return (
      <div className="max-w-4xl mx-auto px-6 py-8">
        <h1 className="text-2xl font-semibold text-notion-text mb-2">
          Hello, {user?.name ?? user?.login}
        </h1>
        <p className="text-sm text-notion-text-secondary mb-4">
          Select a team in the sidebar or create a new one.
        </p>
        <Link
          to="/team"
          className="text-sm text-blue-600 underline"
          data-testid="dashboard-pick-team"
        >
          Go to Team Members
        </Link>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto px-6 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold text-notion-text">
          Hello, {user?.name ?? user?.login}
        </h1>
        <p className="text-sm text-notion-text-secondary mt-1">
          {currentTeam ? `${currentTeam.name} · ` : ""}
          {currentTeam?.github_repo ? `${currentTeam.github_repo} · ` : ""}
          {isLead ? "Team Lead Dashboard" : "Member Dashboard"}
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-8" data-testid="dashboard-cards">
        {isLead ? (
          <>
            <PRCard title="All Team PRs" count={prs.length} label={`${openCount} open`} />
            <PRCard title="Pending Approval" count={0} label="HITL integration planned" />
            <PRCard title="Done This Week" count={prs.filter((p) => p.is_lgtm).length} label="LGTM" />
          </>
        ) : (
          <>
            <PRCard title="My PRs" count={prs.length} label={`${openCount} open`} />
            <PRCard title="Feedback Received" count={0} label="m4 integration planned" />
            <PRCard title="Learning Progress" count={0} label="Curriculum not completed" />
          </>
        )}
      </div>

      <div className="bg-white border border-notion-border rounded-lg">
        <div className="flex items-center gap-2 px-4 py-3 border-b border-notion-border">
          <GitPullRequest size={16} className="text-notion-text-secondary" />
          <h2 className="text-sm font-medium text-notion-text">
            {isLead ? "Team PR Status" : "My PR Status"}
          </h2>
        </div>
        {prs.length === 0 ? (
          <div className="px-4 py-8 text-center text-sm text-notion-text-secondary">
            No pull requests collected yet. Connect the GitHub webhook to your team repo.
          </div>
        ) : (
          <ul className="divide-y divide-notion-border" data-testid="dashboard-pr-list">
            {prs.map((pr) => (
              <li
                key={pr.id}
                className="flex items-center justify-between gap-4 px-4 py-3"
              >
                <div className="min-w-0">
                  <p className="text-sm font-medium text-notion-text">
                    #{pr.github_pr_number}
                    {isLead && (
                      <span className="text-notion-text-secondary font-normal">
                        {" "}
                        · @{pr.author_login}
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-notion-text-secondary capitalize">
                    {pr.status}
                    {pr.is_lgtm ? " · LGTM" : ""}
                  </p>
                </div>
                {pr.github_pr_url && (
                  <a
                    href={pr.github_pr_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex-shrink-0 text-notion-text-secondary hover:text-notion-text"
                    aria-label="Open on GitHub"
                  >
                    <ExternalLink size={14} />
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
