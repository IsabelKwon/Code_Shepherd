/**
 * Team management page — member CRUD (switching and creating teams is in the sidebar).
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { teamsApi, usersApi } from "../lib/api";
import { useTeamContext } from "../contexts/TeamContext";
import { Search, UserMinus, UserPlus } from "lucide-react";

interface Member {
  id: string;
  user_id: string;
  role: "lead" | "member";
  joined_at: string;
  login: string;
  name: string;
  avatar_url: string | null;
}

interface UserResult {
  id: string;
  login: string;
  name: string | null;
  avatar_url: string | null;
}

function MemberAvatar({
  login,
  name,
  avatarUrl,
  size = "md",
}: {
  login: string;
  name: string;
  avatarUrl: string | null;
  size?: "sm" | "md";
}) {
  const dim = size === "sm" ? "w-5 h-5" : "w-7 h-7";
  const text = size === "sm" ? "text-[10px]" : "text-xs";
  if (avatarUrl) {
    return (
      <img src={avatarUrl} alt={login} className={`${dim} rounded-full object-cover`} />
    );
  }
  const initial = (name || login || "?")[0]?.toUpperCase() ?? "?";
  return (
    <div
      className={`${dim} rounded-full bg-gray-200 flex items-center justify-center ${text} text-gray-600`}
    >
      {initial}
    </div>
  );
}

export default function Team() {
  const queryClient = useQueryClient();
  const {
    teams,
    currentTeamId,
    setCurrentTeamId,
    clearCurrentTeam,
    role,
  } = useTeamContext();
  const [memberSearch, setMemberSearch] = useState("");
  const [githubIdInput, setGithubIdInput] = useState("");
  const [searchResults, setSearchResults] = useState<UserResult[]>([]);
  const [inviteMessage, setInviteMessage] = useState<string | null>(null);

  const selectedTeamId = currentTeamId;

  useEffect(() => {
    if (!selectedTeamId && teams.length > 0) {
      setCurrentTeamId(teams[0].id);
    }
  }, [selectedTeamId, teams, setCurrentTeamId]);

  const { data: members = [] } = useQuery<Member[]>({
    queryKey: ["team-members", selectedTeamId],
    queryFn: () =>
      selectedTeamId
        ? teamsApi.getMembers(selectedTeamId).then((r) => r.data)
        : [],
    enabled: !!selectedTeamId,
  });

  const isLead = role === "lead";

  const deleteTeam = useMutation({
    mutationFn: (id: string) => teamsApi.delete(id),
    onSuccess: (_data, id) => {
      queryClient.invalidateQueries({ queryKey: ["teams"] });
      if (selectedTeamId === id) clearCurrentTeam();
    },
  });

  const inviteMember = useMutation({
    mutationFn: (payload: { user_id?: string; github_id?: string }) =>
      teamsApi.createInvitation(selectedTeamId!, payload),
    onSuccess: () => {
      setInviteMessage("Team invitation sent");
      setMemberSearch("");
      setGithubIdInput("");
      setSearchResults([]);
      setTimeout(() => setInviteMessage(null), 3000);
    },
    onError: () => {
      setInviteMessage("The invitation failed. Check the GitHub ID.");
      setTimeout(() => setInviteMessage(null), 4000);
    },
  });

  const removeMember = useMutation({
    mutationFn: (userId: string) =>
      teamsApi.removeMember(selectedTeamId!, userId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["team-members", selectedTeamId] });
    },
  });

  const updateRole = useMutation({
    mutationFn: ({ userId, role: newRole }: { userId: string; role: string }) =>
      teamsApi.updateMemberRole(selectedTeamId!, userId, newRole),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["team-members", selectedTeamId] });
    },
  });

  const handleSearch = async (query: string) => {
    setMemberSearch(query);
    if (query.length < 2) {
      setSearchResults([]);
      return;
    }
    const res = await usersApi.search(query);
    setSearchResults(res.data);
  };

  const handleGithubInvite = () => {
    const gid = githubIdInput.trim();
    if (!gid || !selectedTeamId) return;
    inviteMember.mutate({ github_id: gid });
  };

  if (teams.length === 0) {
    return (
      <div className="max-w-4xl mx-auto px-6 py-8">
        <h1 className="text-2xl font-semibold text-notion-text mb-4">Team Members</h1>
        <p className="text-sm text-notion-text-secondary">
          You are not in any team. Create one in the sidebar.
        </p>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto px-6 py-8">
      <h1 className="text-2xl font-semibold text-notion-text mb-2">Team Members</h1>
      <p className="text-sm text-notion-text-secondary mb-6">
        Switch or create teams in the sidebar workspace.
      </p>

      <div className="flex flex-wrap items-center gap-2 mb-6">
        <label htmlFor="team-page-switcher" className="text-sm text-notion-text-secondary">
          Team to edit
        </label>
        <select
          id="team-page-switcher"
          value={selectedTeamId ?? ""}
          onChange={(e) => setCurrentTeamId(e.target.value)}
          className="text-sm border border-notion-border rounded px-2 py-1.5"
          data-testid="team-page-switcher"
        >
          {teams.map((team) => (
            <option key={team.id} value={team.id}>
              {team.name}
            </option>
          ))}
        </select>
        {isLead && selectedTeamId && (
          <button
            type="button"
            onClick={() => deleteTeam.mutate(selectedTeamId)}
            className="text-xs px-2 py-1 rounded border border-red-200 text-red-600 hover:bg-red-50"
            data-testid={`delete-team-${selectedTeamId}`}
          >
            Delete team
          </button>
        )}
      </div>

      {selectedTeamId ? (
        <div className="bg-white border border-notion-border rounded-lg">
          <div className="px-4 py-3 border-b border-notion-border">
            <h2 className="text-sm font-medium text-notion-text">Manage Members</h2>
            {!isLead && (
              <p className="text-xs text-notion-text-secondary mt-1">
                Only the team lead can add or remove members.
              </p>
            )}
          </div>

          <div className="p-4">
            {isLead && (
              <div className="mb-4 space-y-3">
                {inviteMessage && (
                  <p className="text-xs text-notion-text-secondary" role="status">
                    {inviteMessage}
                  </p>
                )}
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={githubIdInput}
                    onChange={(e) => setGithubIdInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") handleGithubInvite();
                    }}
                    placeholder="GitHub ID (e.g. octocat)"
                    className="flex-1 text-sm border border-notion-border rounded px-3 py-2 focus:outline-none focus:ring-1 focus:ring-notion-text"
                    data-testid="github-id-invite-input"
                  />
                  <button
                    type="button"
                    onClick={handleGithubInvite}
                    disabled={!githubIdInput.trim() || inviteMember.isPending}
                    className="text-sm px-3 py-2 rounded border border-notion-border hover:bg-sidebar-hover disabled:opacity-50"
                    data-testid="github-id-invite-button"
                  >
                    Invite
                  </button>
                </div>
                <div className="relative">
                  <Search
                    size={14}
                    className="absolute left-3 top-1/2 -translate-y-1/2 text-notion-text-secondary"
                  />
                  <input
                    type="text"
                    value={memberSearch}
                    onChange={(e) => void handleSearch(e.target.value)}
                    placeholder="Search users (GitHub ID or name)"
                    className="w-full text-sm border border-notion-border rounded pl-8 pr-3 py-2 focus:outline-none focus:ring-1 focus:ring-notion-text"
                    data-testid="user-search-input"
                  />
                </div>

                {searchResults.length > 0 && (
                  <div className="mt-1 border border-notion-border rounded bg-white shadow-sm max-h-40 overflow-y-auto">
                    {searchResults.map((u) => (
                      <div
                        key={u.id}
                        className="flex items-center justify-between px-3 py-2 hover:bg-sidebar-hover"
                      >
                        <div className="flex items-center gap-2">
                          <MemberAvatar
                            login={u.login}
                            name={u.name ?? u.login}
                            avatarUrl={u.avatar_url}
                            size="sm"
                          />
                          <span className="text-sm text-notion-text">@{u.login}</span>
                          {u.name && (
                            <span className="text-xs text-notion-text-secondary">
                              {u.name}
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => inviteMember.mutate({ user_id: u.id })}
                          className="p-1 rounded hover:bg-sidebar-active text-notion-text-secondary"
                          data-testid={`invite-member-${u.id}`}
                          aria-label={`Invite ${u.login}`}
                        >
                          <UserPlus size={14} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="space-y-2">
              {members.map((m) => (
                <div
                  key={m.id}
                  className="flex items-center justify-between py-2 border-b border-notion-border last:border-0"
                  data-testid={`member-${m.user_id}`}
                >
                  <div className="flex items-center gap-3">
                    <MemberAvatar
                      login={m.login}
                      name={m.name}
                      avatarUrl={m.avatar_url}
                    />
                    <div>
                      <span className="text-sm text-notion-text">
                        {m.name || m.login}
                      </span>
                      <span className="text-xs text-notion-text-secondary ml-1">
                        @{m.login}
                      </span>
                      <span
                        className={`ml-2 text-xs px-1.5 py-0.5 rounded-full ${
                          m.role === "lead"
                            ? "bg-amber-100 text-amber-700"
                            : "bg-gray-100 text-gray-600"
                        }`}
                        data-testid={`member-role-${m.user_id}`}
                      >
                        {m.role === "lead" ? "Team Lead" : "Member"}
                      </span>
                    </div>
                  </div>

                  {isLead && (
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() =>
                          updateRole.mutate({
                            userId: m.user_id,
                            role: m.role === "lead" ? "member" : "lead",
                          })
                        }
                        className="text-xs px-2 py-1 rounded border border-notion-border hover:bg-sidebar-hover text-notion-text-secondary"
                        data-testid={`toggle-role-${m.user_id}`}
                      >
                        {m.role === "lead" ? "Make member" : "Make lead"}
                      </button>
                      <button
                        type="button"
                        onClick={() => removeMember.mutate(m.user_id)}
                        className="p-1.5 rounded hover:bg-red-100 text-notion-text-secondary hover:text-red-500"
                        data-testid={`remove-member-${m.user_id}`}
                        aria-label="Remove member"
                      >
                        <UserMinus size={14} />
                      </button>
                    </div>
                  )}
                </div>
              ))}

              {members.length === 0 && (
                <p className="text-sm text-notion-text-secondary text-center py-4">
                  No members
                </p>
              )}
            </div>
          </div>
        </div>
      ) : (
        <p className="text-sm text-notion-text-secondary">Select a team.</p>
      )}
    </div>
  );
}
