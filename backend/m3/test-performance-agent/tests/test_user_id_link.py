"""Dev4 request — checks that issues are linked to a 'person (user)'.

Link structure:
  scan_issues.scan_id  →  scan_executions(id)  →  user_id of that row
Dev3 does not write user_id directly. Dev1 creates the scan_executions row (which
contains user_id), and Dev3 only adds scan_issues child rows with the given scan_id.
So the issue→person trace works through the scan_id foreign key.

⚠️ Column name: the actual GCP schema has `user_id uuid (FK users)`. The local demo SQLite has
the same role but the column is named `developer_id`. (Only the name differs, the meaning is the same — agreed: the local one
will be aligned at the GCP handoff; leave it alone for now.)

This test pins down locally that the join 'issue → parent scan row → person identifier' works.
The same check for the GCP path (user_id column) is in test_task13_persist.py (requires POSTGRES_URL).
"""
import sqlite3

import persist as p
from contracts import (AgentOutput, Developer, Dev3Input, Issue, RepoInfo,
                       SummaryCount)


def test_issue_joins_back_to_person_via_scan_id(tmp_path):
    """A scan_issues → scan_executions join links an issue to a person identifier."""
    inp = Dev3Input(
        task_id="t", scan_id=7, pr_id="PR", pr_diff="",
        repo=RepoInfo(clone_url="", commit_sha=""),
        developer=Developer(id="user-uuid-123"),
    )
    out = AgentOutput(
        task_id="t", scan_id=7, pr_id="PR", agent="performance",
        issues=[Issue(severity="Major", file="src/x.py", line=1,
                      message="N+1", rule_id="PERF-002")],
        summary=SummaryCount(major=1),
    )

    db = str(tmp_path / "d.db")
    orig = p.DB_PATH
    p.DB_PATH = db
    try:
        # inp given → creates the scan_executions parent row (including the person identifier)
        p.persist(7, [out], inp=inp)
    finally:
        p.DB_PATH = orig

    conn = sqlite3.connect(db)
    conn.executescript(p.SCHEMA)
    row = conn.execute(
        "SELECT se.developer_id "  # user_id in GCP (same role)
        "FROM scan_issues si "
        "JOIN scan_executions se ON si.scan_id = se.id "
        "WHERE si.scan_id = 7"
    ).fetchone()
    conn.close()

    # Can be traced from issue → scan → person identifier
    assert row == ("user-uuid-123",)
