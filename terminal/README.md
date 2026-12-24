# AUTOCLIP AI Terminal

Isolated Cloudflare Worker backend for a password-authenticated, cross-device terminal client.

## Scope
- One-time account bootstrap protected by a deployment-only secret and serialized by a unique D1 lock.
- Passwords are never sent in raw form. The Termux client derives a 256-bit key using PBKDF2-HMAC-SHA256 with a per-account salt and 600,000 iterations. The Worker stores only an HMAC verifier using a separate server-side pepper.
- Random 256-bit bearer sessions; only SHA-256 token hashes are stored.
- 30-day sessions with explicit logout/revocation.
- Login-attempt throttling by source IP and username.
- Chat through Cloudflare Workers AI with a per-user rate limit; no paid-provider fallback.
- Read-only status and task lookup through the existing Bridge when configured.
- No task submission, video processing, repository mutation, or deployment command is exposed in this MVP.

## Termux client
The client uses Python standard library only. After the Worker is deployed and this branch is merged:

    pkg install python curl
    curl -fsSL https://raw.githubusercontent.com/zianrm36-netizen/autoclip-infinity/main/termux/install.sh | bash
    autoclip bootstrap
    autoclip

Bootstrap is a one-time administrator action. It requires the temporary bootstrap secret and creates the first AUTOCLIP account. Remove the server-side bootstrap secret immediately afterward. Normal login asks for the AUTOCLIP ID and password; the password stays on the device and only the derived key is sent over HTTPS. The client stores only a bearer session token in ~/.config/autoclip/config.json with owner-only permissions; it never stores the password. On a new phone, install and log in again.

## Deployment gates
1. Create a dedicated D1 database named autoclip-terminal-db and set its ID in wrangler.toml.
2. Apply migrations and deploy the Worker.
3. Configure Workers AI with the current model ID in wrangler.toml. Its free allowance is finite; exhaustion has no paid fallback.
4. Set a random PASSWORD_PEPPER of at least 32 characters as a Worker secret.
5. Temporarily set BOOTSTRAP_SECRET, run the one-time bootstrap over HTTPS, then remove BOOTSTRAP_SECRET immediately.
6. Configure BRIDGE_URL and BRIDGE_SHARED_SECRET only after confirming the isolated Bridge environment.
7. Verify health, bootstrap-once, login, revocation, throttling, task-read proxy, chat rate limiting, and AI chat.

No Cloudflare account, secret, D1 resource, permission, or deployment has been changed by adding these source files.
