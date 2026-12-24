# No-Card Cloudflare PWA Architecture (Proposal)

**Status:** design proposal only; not deployed or connected to production accounts.  
**Decision driver:** the operator has DANA only and does not have a credit/debit card. The design must not require a payment card, paid plan, or automatic billing.

## 1. Decision

Do not deploy LibreChat on the currently identified no-card free container hosts.

- Render Free offers 512 MB RAM, sleeps after 15 minutes idle, and has no persistent disk; LibreChat documents a 1 GiB minimum and recommends 2 GiB for a smoother full Docker Compose setup.
- Hugging Face Spaces currently requires a paid plan to create a Docker/Gradio compute Space for personal accounts; static Spaces are free but cannot host the LibreChat server.
- Other no-card container candidates found have 512 MB shared/limited compute and sleep or impose monthly-hour limits.

Instead, investigate a **Cloudflare-native installable PWA**: a lightweight chat interface served as static assets, a Cloudflare Worker as the chat/API gateway, Workers AI for inference within the Free allocation, and a remote MCP endpoint using Streamable HTTP for the read-only AUTOCLIP tools. This is a change from the earlier LibreChat + Switchboard plan; Switchboard is not assumed to work with this design.

The PWA can be added to the Android home screen and launched like an app. It is not a native APK and does not require a Termux process or local video processing.

## 2. Free-tier constraints and hard stops

As checked on 2026-12-24 against Cloudflare's current documentation:

- Workers Free: 100,000 requests/day, 10 ms CPU time per invocation, 128 MB memory, and 50 subrequests/request.
- Workers AI: 10,000 Neurons/day on the Free plan. Exceeding the free allocation on Workers Free causes further operations to fail; do not upgrade to Workers Paid or configure paid billing as a fallback.
- Remote MCP servers can be hosted on Cloudflare Workers using Streamable HTTP. A stateless handler can keep durable state in a binding such as D1, KV, or Durable Objects.
- No long-running Python process, FFmpeg process, or video processing is to run inside a Worker.

These limits mean the PWA is suitable for a small, single-operator chat/control surface and read-only job inspection, not for heavy media processing or guaranteed unlimited AI chat. Model selection must be limited to a model available under the free allocation without a paid billing method. If the daily allowance is exhausted, return a clear quota-exhausted response and stop.

## 3. Proposed components

1. **Installable PWA**
   - Static HTML/CSS/JavaScript, manifest, and service worker.
   - Served from Cloudflare Pages or Worker static assets.
   - User opens it in Android Chrome and chooses “Add to Home screen”.
   - No public registration; single-operator access only.
   - Do not claim it is Switchboard or a native Android application.

2. **Chat/API Worker**
   - Authenticated through Cloudflare Access.
   - Calls Workers AI only within the Free plan allowance.
   - Holds chat orchestration and tool dispatch server-side; no provider credentials in browser code.
   - Enforces request size, timeout, rate limits, and a strict per-user identity check.
   - Does not proxy arbitrary URLs or expose arbitrary code execution.

3. **Remote MCP / AUTOCLIP tool surface**
   - Use Cloudflare's Streamable HTTP MCP transport.
   - Initially expose only the existing read-only tools: list scoped Drive inputs, get job status, list job results, and get bounded job report.
   - Keep Drive access pinned to the dedicated `AUTOCLIP_INFINITY` root and exact INPUT/OUTPUT child folders.
   - Bridge requests use server-side Cloudflare Access service credentials; never expose them to the PWA.
   - No create-job, cancel-job, upload, delete, move, or overwrite tools.

4. **Storage**
   - Prefer local browser storage for initial chat history if no cloud database is required.
   - If D1 is later needed, add only after a separate design/test for retention, user scoping, and quota behavior.
   - Do not store Google refresh tokens, Cloudflare secrets, or other credentials in browser storage.

## 4. Security and operational requirements

- Cloudflare Access must protect both the PWA/API and any remote MCP endpoint; no unauthenticated public MCP endpoint.
- Enforce one configured operator identity. Reject missing or mismatched identity.
- Use server-side secrets only; do not paste secrets into GitHub, source files, chat, or browser JavaScript.
- Deny redirects and arbitrary destination URLs for all outbound service calls.
- Keep the current Drive root restriction and parent-ID validation.
- No background polling designed to keep free services awake.
- No automatic paid-plan upgrade, billing fallback, paid model, or paid external API.
- Provide clear UI states for free quota exhaustion, sleeping/unavailable upstream, authentication failure, and service errors.
- Do not run real video processing through this chat gateway. It may inspect job state and final artifacts only.

## 5. Migration plan

1. Keep the existing LibreChat/Switchboard implementation as a documented fallback, but do not deploy it to an undersized host.
2. Prototype the PWA UI and Worker API in a separate feature branch using synthetic data only.
3. Implement the remote MCP endpoint with synthetic read-only tools first.
4. Add tests for authentication failure, identity mismatch, tool allowlist, request limits, quota handling, and rejection of arbitrary URLs.
5. Review Cloudflare Workers AI model/tool-calling support and exact Free-plan availability before selecting a model.
6. Only after the prototype passes CI, request explicit approval before creating or modifying Cloudflare resources, setting secrets, changing Access policies, or deploying.
7. Connect read-only Drive/Bridge providers only after explicit approval for authentication and secret configuration.
8. Keep write/job-creation tools disabled unless separately approved.

## 6. Explicit non-goals

- No paid hosting, paid API, or credit-card workaround.
- No attempt to evade provider limits or keep sleeping services alive.
- No production deployment or account changes as part of this proposal.
- No changes to existing Drive INPUT or OUTPUT data.
- No merge of draft PRs without explicit approval.

## 7. Sources

- Cloudflare Workers limits: https://developers.cloudflare.com/workers/platform/limits/
- Cloudflare Workers AI pricing and free allocation: https://developers.cloudflare.com/workers-ai/platform/pricing/
- Cloudflare remote MCP server guide: https://developers.cloudflare.com/agents/model-context-protocol/guides/remote-mcp-server/
- LibreChat Docker requirements: https://www.librechat.ai/docs/local/docker
- Render Docker hosting limits: https://render.com/hosting/docker
- Hugging Face Spaces overview: https://huggingface.co/docs/hub/spaces-overview
- SnapDeploy free tier: https://snapdeploy.dev/
- blitz.cloud free Docker guide: https://blitz.cloud/guides/deploy-docker-container-free/
