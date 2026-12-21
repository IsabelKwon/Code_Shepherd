"""Local HMAC preflight — signs the demo PR#4 payload and sends it to m1 /triggers/pr.

Purpose: check that m1's github_webhook_secret is right (= not 401) + that the ingest path works.
While the team is not registered, 200 skipped is normal (the signature passes, ingest skips on 404).
Once the user registers the repo on the website, running it again goes through as dispatched.
"""
import hashlib
import hmac
import json
import os
import urllib.error
import urllib.request

SECRET = os.environ.get(
    "GITHUB_WEBHOOK_SECRET",
    "d179fe30e4e4550c7452a94b2b6ebfd2bc7b50eb1ba63815fe114bc31317d840",
)
M1_URL = os.environ.get("M1_URL", "http://127.0.0.1:8001")
AUTHOR = os.environ.get("PR_AUTHOR", "kskt1234-netizen")

payload = {
    "action": "opened",
    "number": 4,
    "repository": {
        "full_name": "kskt1234-netizen/-dev3-demo",
        "clone_url": "https://github.com/kskt1234-netizen/-dev3-demo.git",
    },
    "pull_request": {
        "number": 4,
        "user": {"login": AUTHOR},
        "diff_url": "https://github.com/kskt1234-netizen/-dev3-demo/pull/4.diff",
        "head": {
            "sha": "27f5c96142260206ce714da1294aefbbddb0f4f6",
            "repo": {"clone_url": "https://github.com/kskt1234-netizen/-dev3-demo.git"},
        },
    },
    "sender": {"login": AUTHOR},
}

body = json.dumps(payload).encode()
sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
req = urllib.request.Request(
    f"{M1_URL}/triggers/pr",
    data=body,
    headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    method="POST",
)
try:
    with urllib.request.urlopen(req, timeout=120) as r:
        print("HTTP", r.status)
        print(r.read().decode())
except urllib.error.HTTPError as e:
    print("HTTP", e.code)
    print(e.read().decode())
