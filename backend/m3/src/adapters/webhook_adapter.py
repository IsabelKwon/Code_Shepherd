"""GitHub webhook adapter (Flask) — owned by the main session.

- Default mode (D4, once the webhook is go): pull_request event → fetch diff/files → src.graph.run_review()
  → POSTs comment_md to the PR.
- `--probe` mode (D1 90-minute check): posts a fixed comment that only proves the chain
  [receive → verify signature → fetch diff → POST comment], without the pipeline.

Reused source: the patterns in server.py (HMAC verification, event filter, serial background
processing) and gateway.fetch_pr_diff() (Accept: v3.diff) of the Code-Shepherd webhook-gateway. The registry, Postgres and
pr-comment-agent paths were cut for v2, so they are not brought in.

Run: make webhook  (probe: .venv\\Scripts\\python -m src.adapters.webhook_adapter --probe)
Expose: connect an ngrok tunnel to WEBHOOK_PORT (default 5000).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import threading
import urllib.request
from datetime import datetime, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, request

load_dotenv()  # .env in the repo root (never print key values anywhere)

app = Flask(__name__)
WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
PORT = int(os.getenv("WEBHOOK_PORT", "5000"))
PROBE_MODE = "--probe" in sys.argv
API = "https://api.github.com"

# Process one PR at a time (keeps the original pattern — controls LLM call concurrency/cost)
_PROCESS_LOCK = threading.Lock()


def _verify_signature(payload: bytes, signature: str) -> bool:
    """Verifies GitHub X-Hub-Signature-256. Skipped if the secret is not set (local demo only)."""
    if not WEBHOOK_SECRET:
        return True
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def _gh(path: str, *, accept: str = "application/vnd.github+json",
        data: dict | None = None, method: str = "GET") -> str:
    req = urllib.request.Request(API + path, method=method)
    req.add_header("Accept", accept)
    req.add_header("Authorization", f"Bearer {GITHUB_TOKEN}")
    req.add_header("User-Agent", "dev3-review-agent")
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, body, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_pr_diff(full_name: str, pr_number: int) -> str:
    """Fetches the PR's unified diff — works with repo + number even if the payload has no diff body (criterion ①)."""
    return _gh(f"/repos/{full_name}/pulls/{pr_number}", accept="application/vnd.github.v3.diff")


def fetch_pr_files(full_name: str, pr_number: int) -> list[str]:
    raw = _gh(f"/repos/{full_name}/pulls/{pr_number}/files?per_page=100")
    return [f["filename"] for f in json.loads(raw)]


def post_pr_comment(full_name: str, pr_number: int, body_md: str) -> int:
    raw = _gh(f"/repos/{full_name}/issues/{pr_number}/comments", data={"body": body_md}, method="POST")
    return json.loads(raw)["id"]


def _handle(full_name: str, pr_number: int, action: str, pr_author: str | None = None) -> None:
    with _PROCESS_LOCK:
        try:
            diff = fetch_pr_diff(full_name, pr_number)
            files = fetch_pr_files(full_name, pr_number)
            if PROBE_MODE:
                ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
                comment = (
                    "**[dev3-mvp webhook probe]** chain OK: received -> signature verified -> "
                    f"diff fetched -> comment posted\n\n"
                    f"- action: `{action}` / diff: {len(diff.splitlines())} lines / "
                    f"files: {len(files)} / at: {ts}"
                )
            else:
                from contracts import ReviewInput
                from src.graph import run_review
                from src.adapters.db_adapter import insert_review_issues

                out = run_review(ReviewInput(
                    diff=diff, file_paths=files,
                    repo_meta={"repo": full_name, "pr_number": pr_number, "source": "webhook"},
                ))
                comment = out.comment_md
                # After ⑤: violation findings → review_issue INSERT (only when ENABLE_DB_WRITE=true)
                insert_review_issues(
                    out.findings or [],
                    pr_number=pr_number,
                    repository=full_name,
                    github_id=pr_author,
                    diff=diff,
                )
            cid = post_pr_comment(full_name, pr_number, comment)
            print(f"[webhook] PR #{pr_number} ({action}) comment_id={cid} "
                  f"mode={'probe' if PROBE_MODE else 'review'}", flush=True)
        except Exception as e:  # noqa: BLE001 — keeping the server alive comes first; the cause goes to the log
            print(f"[webhook] PR #{pr_number} FAILED: {type(e).__name__}: {e}", flush=True)


@app.route("/webhook", methods=["POST"])
def webhook():
    if not _verify_signature(request.data, request.headers.get("X-Hub-Signature-256", "")):
        return jsonify({"error": "invalid signature"}), 401
    event = request.headers.get("X-GitHub-Event", "")
    data = request.get_json(silent=True) or {}
    if event == "pull_request" and data.get("action") in ("opened", "synchronize"):
        full_name = data["repository"]["full_name"]
        pr_number = data["pull_request"]["number"]
        pr_author = data["pull_request"].get("user", {}).get("login")
        print(f"[webhook] received pull_request.{data['action']} PR #{pr_number}", flush=True)
        threading.Thread(target=_handle, args=(full_name, pr_number, data["action"], pr_author), daemon=True).start()
        return jsonify({"status": "accepted", "pr": pr_number}), 202
    return jsonify({"status": "ignored", "event": event}), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "mode": "probe" if PROBE_MODE else "review"})


def main() -> None:
    print(f"[webhook] starting mode={'probe' if PROBE_MODE else 'review'} port={PORT}", flush=True)
    app.run(host="127.0.0.1", port=PORT)


if __name__ == "__main__":
    main()
