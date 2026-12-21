# GitHub Webhook → Local Testing With ngrok (A Method That Always Works) · For the Team

> **Purpose**: when you open a real GitHub PR, receive its webhook on **m1 running on your laptop (localhost:8001)**
> and really run the whole pipeline (m1 → m2/m3 → m4) locally.
>
> **This one document is enough**: ① follow it yourself, or ② ask an agent such as Claude to "do this" and it can run it as-is.
> (See §"🤖 Let an Agent Do It" at the bottom)

```
GitHub (PR opened) → webhook → ngrok public address (https://xxxx.ngrok-free.app)
   → your m1 (localhost:8001) /triggers/pr → api-core(ingest) → m2/m3 → m4
```

---

## ⚠️ Why This Method (Summary of Past Trouble)
- **ngrok installed with winget is far too old (3.3.1)** → rejected by the ngrok server (`ERR_NGROK_121`, "agent too old", 3.20.0 or later required) + config file version conflict (`unknown version '3'`).
- **The install folder is not on PATH**: `ngrok: CommandNotFoundException` (the VS Code integrated terminal in particular keeps the old PATH until it restarts).

→ **2 rules that solve it (this is the key part):**
> ① **Install the latest ngrok directly** in a simple location, `C:\ngrok` (do not use winget)
> ② **Always run it with the full path `C:\ngrok\ngrok.exe`** (PATH does not matter → "command not found" never happens)

---

## 0. Prerequisites
- The local stack must be running: **frontend(5173) · api-core(8000) · m1(8001) · m2(8003) · m3(8004) · m4(8005)**
- m1 webhook secret = the **`GITHUB_WEBHOOK_SECRET` value in the root `.env`** (enter the same value in the §5 webhook settings)
- Your own **ngrok authtoken** (copy it from https://dashboard.ngrok.com/get-started/your-authtoken)

---

## 1. ⭐ Install the Latest ngrok (PowerShell — Copy and Paste the Whole Block)
```powershell
$dir = "C:\ngrok"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Invoke-WebRequest -Uri "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip" -OutFile "$dir\ngrok.zip"
Expand-Archive -Path "$dir\ngrok.zip" -DestinationPath $dir -Force
Remove-Item "$dir\ngrok.zip" -Force
& "$dir\ngrok.exe" version
```
→ Success if the last line shows **`ngrok version 3.20.0` or later**. (You can ignore the old winget version from now on)

## 2. Register Your ngrok Token (First Time Only)
```powershell
& "C:\ngrok\ngrok.exe" config add-authtoken <your_ngrok_token>
```
> ⚠️ Replace `<your_ngrok_token>` with the **real token** copied from the dashboard (not this literal text). The token is a secret, so never write it in this document, in chat or in git.

## 3. Verify (Both Must Pass)
```powershell
& "C:\ngrok\ngrok.exe" version       # 3.20.0 or later?
& "C:\ngrok\ngrok.exe" config check  # "Valid configuration file" ?
```

## 4. Start the Tunnel
```powershell
& "C:\ngrok\ngrok.exe" http 8001
```
→ Success if you see this:
```
Session Status   online
Forwarding       https://xxxx.ngrok-free.app -> http://localhost:8001
```
Copy the **`https://xxxx.ngrok-free.app`** address. ⚠️ **Keep this terminal open** (closing it ends the tunnel).

---

## 5. Register the Webhook in the GitHub Repo
Repo → **Settings → Webhooks → Add webhook**:

| Field | Value |
|---|---|
| **Payload URL** | `https://xxxx.ngrok-free.app/triggers/pr`  ← **`/triggers/pr` at the end is required** |
| **Content type** | `application/json` |
| **Secret** | **Exactly the same** as the `GITHUB_WEBHOOK_SECRET` value in the root `.env` |
| **Which events?** | "Let me select individual events" → check only **Pull requests** |
| **Active** | ✓ |

→ Click **Add webhook**.

## 6. Register the Repo on the Website + Trigger a PR
1. Open the **website (http://localhost:5173)** → log in with GitHub → register your repo
   - ⚠️ The repo name must be **exactly right** (`owner/repo`). Otherwise ingest returns 404.
   - This creates the team, user and membership automatically (no manual DB work). The PR author is your account, so it matches automatically.
2. **Open a new PR** in the repo, or **Close → Reopen** an existing PR → the webhook fires.

## 7. Check the Result — GitHub "Recent Deliveries"
Check the response code in the **Recent Deliveries** tab of the webhook settings page:
| Code | Meaning | What to do |
|---|---|---|
| **200** | Success (m1 received it) | ✅ |
| **401** | Signature mismatch | Check that the Secret is the same as in the m1 `.env` |
| **404** | Repo/author/member not matched | Check the repo name, login account and team membership |
| **Red X / timeout** | Did not reach m1 | Check that ngrok is running, the address, and the `/triggers/pr` path |
> If the first delivery is a `ping` (200), that is normal — GitHub sends it when a webhook is registered.

---

## 🤖 Let an Agent (Claude, etc.) Do Everything (Copy and Paste)
If you do not want to do it yourself, give the text below to an agent and it will do §1~§3 for you:
```
Read docs/ngrok_local_webhook_testing_guide.md and carry out §1~§3 exactly as written.
- Install the latest ngrok in C:\ngrok (§1)
- Register my authtoken (§2): <put_my_token_here>
- Verify (§3): check that `ngrok version` is 3.20 or later + that `config check` says "Valid", and report back
I will start the tunnel myself (§4 `& "C:\ngrok\ngrok.exe" http 8001`), because it has to stay open.
Give me only the install and verification results, in a table.
```

---

## Quick Troubleshooting Table
| Symptom | Cause | Solution |
|---|---|---|
| `ngrok: CommandNotFoundException` | PATH problem (winget method) | **Use the full path `C:\ngrok\ngrok.exe` as in this document** → does not happen |
| `unknown version '3'. valid versions are: [1 2]` | Old ngrok cannot read the new config file | Goes away after **installing the latest version (§1)** |
| `ERR_NGROK_121` / "agent too old" | ngrok version below 3.20.0 | **Install the latest version (§1)** |
| `ERR_NGROK_4018` / asks for an authtoken | Token not registered | Register the token, §2 |
| Webhook 401 | Secret mismatch | §5 Secret = same as the m1 `.env` |
| Webhook 404 | Repo/user/member not registered | §6 register the repo on the website + log in yourself |
| The ngrok address changes every time | How the free plan works | Update the §5 Payload URL every time you restart the tunnel |

> 💡 **Free ngrok gives a new public address every time it starts.** After restarting it, change the Payload URL of the GitHub webhook to the new address.
> 💡 In every command, write **`& "C:\ngrok\ngrok.exe"`** instead of `ngrok` (independent of PATH, never fails).
