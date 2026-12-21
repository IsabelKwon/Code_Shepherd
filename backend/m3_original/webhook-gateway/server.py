"""GitHub webhook receiver server (shared gateway).

When a new hire opens a PR, GitHub sends a signal (POST) to this server.
The server extracts the PR info, calls the registered analysis agents and posts a comment.

Run:
    py server.py                 # listens on http://localhost:5000
Then expose it with ngrok:
    ngrok http 5000              # → register the https://xxxx.ngrok.io address as a GitHub webhook

GitHub settings:
    repo Settings → Webhooks → Add webhook
      - Payload URL: https://xxxx.ngrok.io/webhook
      - Content type: application/json
      - Events: select "Pull requests"
"""
from __future__ import annotations

import hashlib
import hmac
import os
import sys
import threading

from flask import Flask, request, jsonify

# Load .env
_envp = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_envp):
    for line in open(_envp, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from registry import PRContext                       # noqa: E402
from gateway import process_pr                        # noqa: E402
import agents.dev3_adapter  # noqa: E402,F401  (registration trigger — importing it registers it)
# 🟢 Dev2 adds one line here: import agents.dev2_adapter

app = Flask(__name__)
WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")


def _verify_signature(payload: bytes, signature: str) -> bool:
    """Verifies the GitHub webhook signature (when a secret is set)."""
    if not WEBHOOK_SECRET:
        return True  # Skip verification if the secret is not set (demo)
    expected = "sha256=" + hmac.new(
        WEBHOOK_SECRET.encode(), payload, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature or "")


@app.route("/webhook", methods=["POST"])
def webhook():
    if not _verify_signature(request.data, request.headers.get("X-Hub-Signature-256", "")):
        return jsonify({"error": "invalid signature"}), 401

    event = request.headers.get("X-GitHub-Event", "")
    data = request.get_json(silent=True) or {}

    # Process only when a PR is opened (opened) or a new commit is pushed (synchronize)
    if event == "pull_request" and data.get("action") in ("opened", "synchronize", "reopened"):
        pr = data["pull_request"]
        ctx = PRContext(
            repo_full_name=data["repository"]["full_name"],
            clone_url=data["repository"]["clone_url"],
            pr_number=data["number"],
            commit_sha=pr["head"]["sha"],
            branch=pr["head"]["ref"],
            author=pr["user"]["login"],
        )
        print(f"\n🔔 PR #{ctx.pr_number} received ({ctx.repo_full_name}, by {ctx.author})")
        # Analyze in the background (respond 200 to GitHub quickly)
        threading.Thread(target=_process_safe, args=(ctx,), daemon=True).start()
        return jsonify({"status": "accepted", "pr": ctx.pr_number}), 202

    return jsonify({"status": "ignored", "event": event}), 200


# Process only one PR at a time (Dev3's sys.modules manipulation is not safe for concurrent runs)
_PROCESS_LOCK = threading.Lock()


def _process_safe(ctx: PRContext):
    import traceback
    with _PROCESS_LOCK:                       # Serialization: prevents clashes
        try:
            print(f"⏳ Processing PR #{ctx.pr_number}...", flush=True)
            out = process_pr(ctx, do_comment=True)
            post = out.get("post") or {}
            print(f"✅ PR #{ctx.pr_number} done — {out.get('issue_count')} issues, "
                  f"verdict={out.get('verdict')}, post={post.get('mode')}", flush=True)
        except Exception:  # noqa: BLE001
            print(f"❌ PR #{ctx.pr_number} failed:", flush=True)
            traceback.print_exc()


@app.route("/health", methods=["GET"])
def health():
    from registry import registered_agents
    return jsonify({
        "status": "ok",
        "registered_agents": [a.name for a in registered_agents()],
    })


if __name__ == "__main__":
    from registry import registered_agents
    print("=" * 60)
    print("  Webhook Gateway started")
    print("=" * 60)
    print(f"  Registered analysis agents: {[a.name for a in registered_agents()]}")
    print("  Webhook URL: http://localhost:5000/webhook")
    print("  Create a public address with ngrok http 5000.")
    print("=" * 60)
    app.run(host="0.0.0.0", port=5000)
