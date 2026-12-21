"""G3 DB verification — tries to connect with DB_HOST/PORT/NAME/USER/PASSWORD."""
from __future__ import annotations
import os
import sys
from dotenv import load_dotenv

load_dotenv()

host = os.getenv("DB_HOST", "")
port = os.getenv("DB_PORT", "5432")
name = os.getenv("DB_NAME", "")
user = os.getenv("DB_USER", "")
password = os.getenv("DB_PASSWORD", "")
cloudsql = os.getenv("CLOUDSQL_INSTANCE_CONNECTION_NAME", "")

print("=== DB environment variable structure ===")
print(f"DB_HOST: {'set' if host else 'missing'} | value length={len(host)}")
print(f"DB_PORT: {port}")
print(f"DB_NAME: {'set' if name else 'missing'}")
print(f"DB_USER: {'set' if user else 'missing'}")
print(f"DB_PASSWORD: {'set' if password else 'missing'}")
print(f"CLOUDSQL_INSTANCE_CONNECTION_NAME: {'set' if cloudsql else 'missing'}")

if not all([host, name, user, password]):
    print("\nRequired DB variables missing — cannot connect")
    sys.exit(1)

import psycopg2  # noqa: E402

# Try a direct TCP connection
print("\n=== SELECT 1 (direct TCP) ===")
try:
    conn = psycopg2.connect(
        host=host, port=int(port), dbname=name,
        user=user, password=password,
        connect_timeout=10, sslmode="require",
    )
    cur = conn.cursor()
    cur.execute("SELECT 1")
    print("SELECT 1:", cur.fetchone(), "— connection OK")

    # users table
    print("\n=== users table schema ===")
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
        print("  users table not found or no permission")

    # pull_requests table
    print("\n=== pull_requests table schema ===")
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
        print("  pull_requests table not found or no permission")

    # review_issues table
    print("\n=== review_issues table schema ===")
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
        print("  review_issues table not found or no permission")

    # List of all tables
    print("\n=== All accessible tables ===")
    cur.execute("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'public'
        ORDER BY table_name
    """)
    tables = [r[0] for r in cur.fetchall()]
    print("  " + ", ".join(tables) if tables else "  none")

    conn.close()
except Exception as exc:
    print(f"Connection failed: {type(exc).__name__}: {str(exc)[:300]}")
    sys.exit(1)
