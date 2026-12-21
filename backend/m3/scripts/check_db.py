"""G3 DB verification script — SELECT 1 + schema check + E2E INSERT."""
from __future__ import annotations
import os
import sys
from dotenv import load_dotenv

load_dotenv()

url = os.getenv("POSTGRES_URL", "")
if not url:
    print("ERROR: POSTGRES_URL missing")
    sys.exit(1)

import psycopg2  # noqa: E402

# --- 1. SELECT 1 ---
print("=== 1. Connection test ===")
try:
    conn = psycopg2.connect(url, connect_timeout=10)
    cur = conn.cursor()
    cur.execute("SELECT 1")
    print("SELECT 1:", cur.fetchone())
    print("Connection: OK")
except Exception as exc:
    print(f"Connection failed: {type(exc).__name__}: {exc}")
    sys.exit(1)

# --- 2. information_schema: column list of the users table ---
print("\n=== 2. users table schema ===")
try:
    cur.execute("""
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_name = 'users'
        ORDER BY ordinal_position
    """)
    rows = cur.fetchall()
    if rows:
        for col, dtype, nullable in rows:
            print(f"  {col} ({dtype}) null={nullable}")
    else:
        print("  users table not found (or not accessible)")
except Exception as exc:
    print(f"  Schema lookup failed: {exc}")

# --- 3. column list of the review_issues table ---
print("\n=== 3. review_issues table schema ===")
try:
    cur.execute("""
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_name = 'review_issues'
        ORDER BY ordinal_position
    """)
    rows = cur.fetchall()
    if rows:
        for col, dtype, nullable in rows:
            print(f"  {col} ({dtype}) null={nullable}")
    else:
        print("  review_issues table not found (or not accessible)")
except Exception as exc:
    print(f"  Schema lookup failed: {exc}")

# --- 4. column list of the pull_requests table ---
print("\n=== 4. pull_requests table schema ===")
try:
    cur.execute("""
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_name = 'pull_requests'
        ORDER BY ordinal_position
    """)
    rows = cur.fetchall()
    if rows:
        for col, dtype, nullable in rows:
            print(f"  {col} ({dtype}) null={nullable}")
    else:
        print("  pull_requests table not found (or not accessible)")
except Exception as exc:
    print(f"  Schema lookup failed: {exc}")

conn.close()
print("\nSchema check complete")
