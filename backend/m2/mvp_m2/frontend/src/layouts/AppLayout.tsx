/**
 * Notion-style sidebar layout.
 * Team workspace + menus that depend on role (lead/member).
 */

import { useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FileText,
  GitPullRequest,
  Home,
  LayoutDashboard,
  LogOut,
  ShieldAlert,
  Plus,
  Search,
  Settings,
  Users,
  Youtube,
} from "lucide-react";
import HeaderNotifications from "../components/HeaderNotifications";
import { useAuth } from "../lib/auth";
import { useTeamContext } from "../contexts/TeamContext";

interface NavItem {
  label: string;
  path: string;
  icon: React.ReactNode;
  leadOnly?: boolean;
  requiresTeam?: boolean;
  testId?: string;
}

const COMMON_NAV: NavItem[] = [
  {
    label: "KMS Knowledge Search",
    path: "/kms",
    icon: <BookOpen size={16} />,
    requiresTeam: true,
    testId: "nav-item-kms",
  },
  {
    label: "PR Code Review",
    path: "/review",
    icon: <GitPullRequest size={16} />,
    requiresTeam: true,
    testId: "nav-item-review",
  },
  {
    label: "Static Analysis · Security",
    path: "/security",
    icon: <ShieldAlert size={16} />,
    requiresTeam: false,
    testId: "nav-item-security",
  },
  {
    label: "Curriculum",
    path: "/learning",
    icon: <LayoutDashboard size={16} />,
    requiresTeam: true,
    testId: "nav-item-learning",
  },
  {
    label: "YouTube Picks",
    path: "/youtube",
    icon: <Youtube size={16} />,
    requiresTeam: true,
    testId: "nav-item-youtube",
  },
];

const MEMBER_NAV: NavItem[] = [
  {
    label: "My Status",
    path: "/",
    icon: <Home size={16} />,
    requiresTeam: true,
    testId: "nav-item-home-member",
  },
];

const LEAD_NAV: NavItem[] = [
  {
    label: "Pending Approval",
    path: "/approvals",
    icon: <ClipboardCheck size={16} />,
    leadOnly: true,
    requiresTeam: true,
    testId: "nav-item-approvals",
  },
  {
    label: "Team Dashboard",
    path: "/",
    icon: <Home size={16} />,
    leadOnly: true,
    requiresTeam: true,
    testId: "nav-item-dashboard",
  },
  {
    label: "KMS Documents",
    path: "/kms/manage",
    icon: <FileText size={16} />,
    leadOnly: true,
    requiresTeam: true,
    testId: "nav-item-kms-manage",
  },
];

const ALWAYS_NAV: NavItem[] = [
  {
    label: "Team Members",
    path: "/team",
    icon: <Users size={16} />,
    requiresTeam: false,
    testId: "nav-item-team",
  },
  {
    label: "Settings",
    path: "/settings",
    icon: <Settings size={16} />,
    requiresTeam: false,
    testId: "nav-item-settings",
  },
];

function TeamWorkspaceSection() {
  const {
    teams,
    teamsLoading,
    currentTeamId,
    currentTeam,
    setCurrentTeamId,
    createTeam,
  } = useTeamContext();
  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState("");
  const [newRepo, setNewRepo] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const handleCreate = async () => {
    if (!newName.trim()) return;
    setCreating(true);
    setCreateError(null);
    try {
      if (!newRepo.trim()) {
        setCreateError("Enter a GitHub repo (owner/repo).");
        return;
      }
      await createTeam(newName.trim(), newRepo.trim());
      setNewName("");
      setNewRepo("");
      setShowCreate(false);
    } catch {
      setCreateError("Failed to create the team.");
    } finally {
      setCreating(false);
    }
  };

  const repoHint = currentTeam?.github_repo ?? null;

  return (
    <div
      className="px-3 py-3 border-b border-sidebar-border space-y-2"
      data-testid="team-workspace-section"
    >
      <p className="text-xs font-medium text-notion-text-secondary uppercase tracking-wide">
        Workspace
      </p>

      {teamsLoading ? (
        <p className="text-xs text-notion-text-secondary">Loading teams...</p>
      ) : teams.length > 0 ? (
        <div className="space-y-1">
          <select
            value={currentTeamId ?? ""}
            onChange={(e) => {
              const v = e.target.value;
              if (v) setCurrentTeamId(v);
            }}
            className="w-full text-sm border border-notion-border rounded px-2 py-1.5 bg-white text-notion-text focus:outline-none focus:ring-1 focus:ring-notion-text"
            data-testid="team-switcher"
            aria-label="Switch team"
          >
            {currentTeamId == null && (
              <option value="" disabled>
                Select a team...
              </option>
            )}
            {teams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
          {repoHint && (
            <p className="text-xs text-notion-text-secondary truncate" title={repoHint}>
              repo: {repoHint}
            </p>
          )}
        </div>
      ) : (
        <p className="text-xs text-notion-text-secondary">
          Select or create a team
        </p>
      )}

      {showCreate ? (
        <div className="space-y-2 rounded border border-notion-border bg-white p-2">
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="Team name"
            className="w-full text-sm border border-notion-border rounded px-2 py-1.5 focus:outline-none focus:ring-1 focus:ring-notion-text"
            data-testid="sidebar-new-team-name"
          />
          <input
            type="text"
            value={newRepo}
            onChange={(e) => setNewRepo(e.target.value)}
            placeholder="GitHub repo (owner/repo)"
            className="w-full text-sm border border-notion-border rounded px-2 py-1.5 focus:outline-none focus:ring-1 focus:ring-notion-text"
            data-testid="sidebar-new-team-repo"
          />
          <p className="text-[10px] text-notion-text-secondary">
            PR webhooks are matched to this repo (Phase 2)
          </p>
          {createError && (
            <p className="text-xs text-red-600">{createError}</p>
          )}
          <div className="flex gap-1">
            <button
              type="button"
              onClick={() => void handleCreate()}
              disabled={creating || !newName.trim()}
              className="flex-1 text-xs py-1.5 rounded bg-notion-text text-white disabled:opacity-50"
              data-testid="team-create-submit"
            >
              {creating ? "Creating..." : "Create"}
            </button>
            <button
              type="button"
              onClick={() => {
                setShowCreate(false);
                setCreateError(null);
              }}
              className="text-xs py-1.5 px-2 rounded border border-notion-border text-notion-text-secondary"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setShowCreate(true)}
          className="flex items-center gap-1.5 w-full text-xs px-2 py-1.5 rounded border border-dashed border-notion-border text-notion-text-secondary hover:bg-sidebar-hover hover:text-notion-text"
          data-testid="team-create-button"
        >
          <Plus size={12} />
          Create a team
        </button>
      )}
    </div>
  );
}

function NavSection({
  title,
  children,
  testId,
}: {
  title: string;
  children: React.ReactNode;
  testId?: string;
}) {
  return (
    <div className="mb-4" data-testid={testId}>
      <p className="px-3 py-1.5 text-[11px] font-semibold text-notion-text-secondary uppercase tracking-wider">
        {title}
      </p>
      <div className="space-y-0.5">{children}</div>
    </div>
  );
}

function NavItemsGroup({
  items,
  navEnabled,
  isPathActive,
}: {
  items: NavItem[];
  navEnabled: boolean;
  isPathActive: (path: string) => boolean;
}) {
  return (
    <>
      {items.map((item) => {
        const enabled = !item.requiresTeam || navEnabled;
        return (
          <NavLinkItem
            key={`${item.path}-${item.label}`}
            item={item}
            enabled={enabled}
            isPathActive={isPathActive}
          />
        );
      })}
    </>
  );
}

function NavLinkItem({
  item,
  enabled,
  isPathActive,
}: {
  item: NavItem;
  enabled: boolean;
  isPathActive: (path: string) => boolean;
}) {
  const baseClass = `
    flex items-center gap-2 px-3 py-1.5 mx-1 rounded text-sm
    transition-colors duration-100
  `;
  const activeClass = "bg-sidebar-active text-notion-text font-medium";
  const inactiveClass =
    "text-notion-text-secondary hover:bg-sidebar-hover hover:text-notion-text";
  const disabledClass = "opacity-40 cursor-not-allowed text-notion-text-secondary";

  if (!enabled) {
    return (
      <span
        className={`${baseClass} ${disabledClass}`}
        aria-disabled="true"
        tabIndex={-1}
        title="Select a team first"
        data-testid={item.testId ? `${item.testId}-disabled` : undefined}
      >
        {item.icon}
        {item.label}
      </span>
    );
  }

  return (
    <Link
      to={item.path}
      className={`${baseClass} ${isPathActive(item.path) ? activeClass : inactiveClass}`}
      data-testid={item.testId}
    >
      {item.icon}
      {item.label}
    </Link>
  );
}

export default function AppLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const { currentTeamId, teamsLoading, role, roleLoading } = useTeamContext();

  const navEnabled = currentTeamId != null && !teamsLoading;
  const isLead = role === "lead";

  const handleLogout = async () => {
    await logout();
    navigate("/login");
  };

  const isActive = (path: string) => {
    if (path === "/") return location.pathname === "/";
    if (path === "/kms") {
      return (
        location.pathname === "/kms" ||
        (location.pathname.startsWith("/kms/") &&
          !location.pathname.startsWith("/kms/manage"))
      );
    }
    return location.pathname === path || location.pathname.startsWith(`${path}/`);
  };

  const commonNavItems = isLead ? COMMON_NAV : [...MEMBER_NAV, ...COMMON_NAV];

  return (
    <div className="flex h-screen overflow-hidden bg-notion-bg">
      <aside
        className={`
          flex-shrink-0 flex flex-col bg-sidebar border-r border-sidebar-border
          transition-all duration-200 ease-in-out
          ${sidebarOpen ? "w-60" : "w-0 overflow-hidden"}
        `}
      >
        <div className="flex items-center justify-between gap-2 px-3 py-3 border-b border-sidebar-border">
          <Link to="/" className="min-w-0 flex-shrink">
            <img
              src="/logo2.png"
              alt="code shepherd"
              className="h-7 w-auto max-w-[148px] object-contain object-left"
              data-testid="sidebar-logo"
            />
          </Link>
          <button
            type="button"
            onClick={() => setSidebarOpen(false)}
            className="p-1 rounded hover:bg-sidebar-hover text-notion-text-secondary"
            aria-label="Close sidebar"
          >
            <ChevronLeft size={16} />
          </button>
        </div>

        <TeamWorkspaceSection />

        <nav className="flex-1 overflow-y-auto py-2" aria-label="Main menu">
          {!navEnabled && (
            <p
              className="px-3 py-1 text-xs text-notion-text-secondary"
              data-testid="nav-disabled-hint"
            >
              Select a team to enable the menu
            </p>
          )}
          {roleLoading && currentTeamId != null && (
            <p className="px-3 py-1 text-xs text-notion-text-secondary">Checking role...</p>
          )}

          <NavSection title="General" testId="nav-section-common">
            <NavItemsGroup
              items={commonNavItems}
              navEnabled={navEnabled}
              isPathActive={isActive}
            />
          </NavSection>

          {isLead && (
            <NavSection title="Team Lead" testId="nav-section-lead">
              <NavItemsGroup
                items={LEAD_NAV}
                navEnabled={navEnabled}
                isPathActive={isActive}
              />
            </NavSection>
          )}

          <div
            className="mt-2 pt-2 border-t border-sidebar-border"
            data-testid="nav-section-footer"
          >
            <NavItemsGroup
              items={ALWAYS_NAV}
              navEnabled={navEnabled}
              isPathActive={isActive}
            />
          </div>
        </nav>

        <div className="border-t border-sidebar-border px-3 py-3">
          <div className="flex items-center gap-2 mb-2">
            {user?.avatar_url ? (
              <img
                src={user.avatar_url}
                alt={user.login}
                className="w-6 h-6 rounded-full"
              />
            ) : (
              <div className="w-6 h-6 rounded-full bg-gray-300 flex items-center justify-center text-xs">
                {user?.login?.[0]?.toUpperCase()}
              </div>
            )}
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-notion-text truncate">
                {user?.name ?? user?.login}
              </p>
              <p className="text-xs text-notion-text-secondary truncate">
                @{user?.login}
                {currentTeamId != null && role && (
                  <span className="ml-1">
                    · {role === "lead" ? "Team Lead" : "Member"}
                  </span>
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void handleLogout()}
            className="flex items-center gap-2 w-full px-2 py-1.5 rounded text-sm text-notion-text-secondary hover:bg-sidebar-hover hover:text-notion-text transition-colors"
            data-testid="logout-button"
          >
            <LogOut size={14} />
            Log out
          </button>
        </div>
      </aside>

      <div className="flex-1 flex flex-col overflow-hidden">
        <header className="flex items-center gap-2 px-4 py-2 border-b border-notion-border bg-notion-bg">
          {!sidebarOpen && (
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              className="p-1 rounded hover:bg-sidebar-hover text-notion-text-secondary"
              aria-label="Open sidebar"
            >
              <ChevronRight size={16} />
            </button>
          )}
          <div className="flex items-center gap-2 flex-1 max-w-md bg-notion-bg-secondary rounded px-3 py-1.5 text-sm text-notion-text-secondary border border-notion-border">
            <Search size={14} />
            <span>Search...</span>
          </div>
          <HeaderNotifications />
        </header>

        <main className="flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
