"""TDD: _validate_sql_v2 — defends against LLM-generated SQL (chat_routes).

A security-critical function. It must pass only a single SELECT + LIMIT + allowed tables
and block every data-modifying / injection pattern.
"""

import pytest

from app.routes.chat_routes import _validate_sql_v2


# ---------------------------------------------------------------------------
# Normal queries that must pass (True)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "SELECT content FROM documents LIMIT 5",
    "SELECT d.title FROM documents d LIMIT 10",
    "SELECT c.content FROM chunks c WHERE c.doc_id IS NOT NULL LIMIT 3",
    "SELECT content FROM documents WHERE doc_id IN (SELECT doc_id FROM chunks) LIMIT 5",
])
def test_valid_select_passes(sql):
    assert _validate_sql_v2(sql) is True


# ---------------------------------------------------------------------------
# Queries that must be blocked (False)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "",                                                              # empty string
    "   ",                                                           # whitespace only
    "NOT A VALID SQL @#$",                                           # parse error
    "SELECT * FROM documents",                                       # missing LIMIT
    "SELECT * FROM documents LIMIT 1; DROP TABLE documents",         # stacked query
    "SELECT title FROM documents UNION SELECT content FROM chunks LIMIT 5",  # UNION
    "INSERT INTO documents (title) VALUES ('x')",                    # INSERT alone
    "UPDATE documents SET title='x' WHERE doc_id='1'",              # UPDATE alone
    "DELETE FROM documents WHERE doc_id='1'",                       # DELETE alone
    "DROP TABLE documents",                                          # DROP
    "SELECT * FROM users LIMIT 5",                                   # disallowed table
    "SELECT password FROM auth_users LIMIT 1",                      # disallowed table 2
    "SELECT * FROM documents WHERE doc_id IN (SELECT id FROM users) LIMIT 1",  # disallowed subquery
    "SELECT 1 LIMIT 1",                                             # no table
])
def test_dangerous_sql_blocked(sql):
    assert _validate_sql_v2(sql) is False


# ---------------------------------------------------------------------------
# 🔴 data-modifying attacks disguised by CTE name — must be blocked (False)
# Vulnerability found: naming a CTE after an allowed table lets inner DML through
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    # CTE disguised as 'documents' → inner DELETE
    "WITH documents AS (DELETE FROM chunks RETURNING chunk_id) SELECT * FROM documents LIMIT 1",
    # CTE disguised as 'chunks' → inner UPDATE
    "WITH chunks AS (UPDATE documents SET title=NULL RETURNING doc_id) SELECT * FROM chunks LIMIT 1",
    # CTE disguised as 'documents' → inner INSERT
    "WITH documents AS (INSERT INTO chunks(content) VALUES('x') RETURNING chunk_id) SELECT * FROM documents LIMIT 1",
])
def test_cte_disguised_dml_blocked(sql):
    assert _validate_sql_v2(sql) is False, (
        "a data-modifying attack disguised as a CTE name was not blocked — "
        "_validate_sql_v2 must detect DELETE/UPDATE/INSERT under a SELECT."
    )
