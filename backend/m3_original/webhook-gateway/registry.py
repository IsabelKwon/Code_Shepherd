"""Plugin registry for analysis agents.

Each teammate only has to 'register' their analysis function here, and when the webhook receives a PR
it calls every registered agent in turn. (Dev2 also registers just one function)

Analysis function rules (contract):
    def analyze(ctx: PRContext) -> list[dict]:
        '''Takes the PR info and returns an issue list (dicts).
        Returned dict format (standard Issue):
          {"severity": "Major", "file": "src/x.py", "line": 7,
           "message": "...", "rule_id": "PERF-002", "suggestion": "..."}
        '''
        ...
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


@dataclass
class PRContext:
    """PR info extracted by the webhook. The input every analysis agent receives."""
    repo_full_name: str          # "owner/repo"
    clone_url: str               # "https://github.com/owner/repo.git"
    pr_number: int
    commit_sha: str
    branch: str
    author: str = ""
    work_dir: str = ""           # Local path of the clone (filled by the gateway)
    pr_diff: str = ""            # unified diff (filled by the gateway)


@dataclass
class RegisteredAgent:
    name: str                    # "test_verification" etc.
    fn: Callable                 # analyze(ctx) -> list[dict]


# ── global registry ──────────────────────────────────────
_AGENTS: list[RegisteredAgent] = []


def register(name: str):
    """Decorator — registers an analysis function with the gateway.

    Example (Dev2):
        @register("security_scan")
        def my_security_analyze(ctx):
            return [{"severity": "Critical", ...}]
    """
    def deco(fn: Callable) -> Callable:
        _AGENTS.append(RegisteredAgent(name=name, fn=fn))
        return fn
    return deco


def register_fn(name: str, fn: Callable) -> None:
    """Registers directly instead of using the decorator (for connecting an existing function)."""
    _AGENTS.append(RegisteredAgent(name=name, fn=fn))


def registered_agents() -> list[RegisteredAgent]:
    return list(_AGENTS)


def clear() -> None:
    """For tests — clears the registrations."""
    _AGENTS.clear()
