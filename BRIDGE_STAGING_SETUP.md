# AUTOCLIP Bridge Staging Setup

This setup is intentionally separate from the production Bridge.

## Isolation

- Worker: `autoclip-bridge-staging`
- D1 database: `autoclip-bridge-staging-db`
- Worker config: `bridge/wrangler.staging.toml`
- Deployment workflow: `.github/workflows/deploy-autoclip-bridge-staging.yml`
- Cloud Runner accepts only a `BRIDGE_BASE_URL` beginning with
  `https://autoclip-bridge-staging.` and uses the dedicated staging secret.

Do not point the staging runner at `autoclip-bridge.zianrm36.workers.dev`.
Do not reuse the production Bridge secret as the staging secret.

## One-time GitHub configuration

In repository Settings -> Secrets and variables -> Actions, add these
repository secrets:

1. `CLOUDFLARE_API_TOKEN`: Cloudflare API token with the minimum required
   account permissions to manage D1 databases and deploy Workers.
2. `CLOUDFLARE_ACCOUNT_ID`: the Cloudflare account ID.
3. `BRIDGE_STAGING_SHARED_SECRET`: a newly generated, unique, high-entropy
   secret. Keep it private; never commit it or paste it into chat.
4. `RCLONE_CONFIG_CONTENT`: the existing Google Drive rclone configuration
   needed by the Cloud Runner. This is read from GitHub Actions secrets.

The current staging workflows explicitly target the isolated Worker URL
`https://autoclip-bridge-staging.zianrm36.workers.dev` and use the dedicated
`BRIDGE_STAGING_SHARED_SECRET`. No separate `BRIDGE_BASE_URL` Actions variable
is consumed by these workflow definitions. If the staging Worker URL changes,
update and review the workflow environment values before dispatching a run.

## Deploy staging

1. Open Actions -> `Deploy AUTOCLIP Bridge Staging`.
2. Select branch `cloud-agent-integration-staging`.
3. Run workflow manually.
4. Confirm the workflow reports the staging health endpoint successfully.
5. Confirm the printed staging Worker base URL matches the hardcoded staging URL in
   `.github/workflows/cloud-agent-runner.yml` and
   `.github/workflows/staging-e2e-adv150.yml`. The current workflows do not
   consume a separate `BRIDGE_BASE_URL` Actions variable; if the URL changes,
   update and review both workflow definitions before dispatching a run.

The workflow creates or reuses only `autoclip-bridge-staging-db`, applies
the Bridge migrations to that database, sets the staging secret, and deploys
only the Worker named `autoclip-bridge-staging`. It does not target the
production Worker or production D1 database.

## Controlled E2E test

Only after staging deployment and Cloud Runner staging configuration are
verified should a process task be inserted into the staging Bridge. The
approved ADV 150 test should use `max_clips: 3`. Do not create that task
against production as a substitute for missing staging configuration.

GitHub Actions schedules are best-effort and are not an always-on service.
