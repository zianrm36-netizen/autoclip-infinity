# LibreChat Hosting Decision — AUTOCLIP INFINITY

Status: recommendation only. No cloud account has been created or changed.

## Requirements

- LibreChat's documented minimum is 1 GiB RAM and 1 vCPU; its default multi-service Docker Compose setup is smoother with at least 2 GB available to Docker.
- Persistent MongoDB storage is required for normal LibreChat data.
- The MCP server needs a private process environment with Python 3.12+ and secret injection.
- The public chat URL must be protected by HTTPS and an authentication gate. Prefer Cloudflare Tunnel/Access; do not expose MongoDB, Bridge shared secrets, or MCP stdio directly.
- A model provider/API key is still required. LibreChat does not include free model inference or an API key.

## Hosting candidates

### Preferred candidate: Oracle Cloud Always Free Ampere A1

Oracle currently documents an Always Free allowance equivalent to 2 OCPUs and 12 GB RAM on Ampere A1, plus 200 GB combined block volume in the home region. That is enough headroom for a modest LibreChat + MongoDB + MCP stack, subject to account/region capacity.

Caveats:
- The VM must be provisioned in the tenancy's home region.
- Always Free A1 capacity may be unavailable in a region at a given time.
- Oracle may reclaim an idle Always Free compute instance if CPU, network, and (for A1) memory utilization remain below its idle thresholds for seven days.
- Account signup commonly requires phone and card verification; the card should not be entered into this repository or chat.
- Configure a budget/compartment quota and use only resources explicitly labeled Always Free. Do not upgrade to Pay As You Go without separate approval.

Official reference: https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm

### Not recommended as the primary persistent host: Render Free

Render's free web services have 512 MB RAM, sleep after 15 minutes without traffic, and have ephemeral local filesystems. LibreChat's documented minimum is 1 GiB RAM. Render Free Postgres expires after 30 days, and MongoDB hosting on Render is paid. It can be used for a short demo, not as the reliable always-on private home for this system.

Official references:
- https://render.com/docs/free
- https://render.com/docs/compute-plans
- https://render.com/hosting/mongodb

### Optional database: MongoDB Atlas Free

Atlas Free clusters provide 512 MB storage and limited throughput/features. They do not remove the need for a persistent app host, and idle free clusters may be paused after 30 days with zero connections. For a single private instance, local MongoDB on the Always Free VM may be simpler; use Atlas only if the user prefers managed DB and accepts its limits.

Official references:
- https://www.mongodb.com/docs/atlas/tutorial/deploy-free-tier-cluster/
- https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/

## Cost expectations

A $0/month hosting path is plausible with Oracle Always Free, but not guaranteed: capacity, account verification, and provider terms apply. Model inference may still be limited or paid. There is no promise of unlimited free AI tokens.

## Approval required before provisioning

1. User confirms an Oracle Cloud account exists or agrees to create one manually; no card or password is shared in chat.
2. User confirms the selected home region and that the planned resources are Always Free.
3. User explicitly approves VM provisioning, Cloudflare Tunnel/Access changes, DNS/endpoint exposure, and secret injection.
4. User approves the model provider and any usage ceilings.
5. After the host exists, deploy LibreChat and the private MCP process, verify login and read-only tools with synthetic data, then test Switchboard connection.
6. Keep create-job/write tools disabled until the user separately approves their release.

## Android client

Switchboard is available on F-Droid. The current listing shows Android 8.0+ minimum and requires the user to supply their own LibreChat server. Install the client only after the private server is online and verified:
https://f-droid.org/en/packages/com.garfiec.librechat/
