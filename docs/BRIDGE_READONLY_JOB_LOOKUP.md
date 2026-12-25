# Bridge read-only job lookup contract

Status: implementation on staging proposal branch; not deployed.

## Endpoint

`GET /v1/dashboard/jobs/{job_id}`

Authentication: the existing Cloudflare Access JWT gate used by `/v1/dashboard/*`. The JWT must pass signature, issuer, audience, and expiry validation, then match one explicitly configured identity allow-list:
- interactive identities whose verified JWT email is in `CF_ACCESS_ALLOWED_EMAILS`; or
- service-token identities whose JWT has `type: "app"`, an empty `sub`, and a `common_name` exactly present in `CF_ACCESS_ALLOWED_SERVICE_TOKEN_IDS`.

Service-token `common_name` is the Cloudflare Access service-token Client ID. The service-token Client Secret is not a JWT claim and must remain only in the adapter host's secret store.

The endpoint:
- accepts only the same bounded job identifier syntax as process tasks;
- searches only `tasks` rows with `action = 'process'` and exact `json_extract(payload_json, '$.job_id')` equality;
- returns a sanitized task summary (task UUID, action, status, timestamps, attempt count and maximum attempts);
- does not return source filename, payload, result body, error text, lease owner, lease token, or credentials;
- returns the same 404 shape for unknown job IDs; and
- is GET-only under the existing read-only dashboard route.

The unique process-job index from migration 0005 ensures at most one matching process task.

## Identity boundary

This route authenticates an approved Cloudflare Access operator or explicitly allow-listed service client, not an arbitrary LibreChat end user. It does **not** establish per-user job ownership. The chat adapter must therefore remain single-operator/private until a separate identity mapping and ownership policy is designed and tested. The adapter's `user_can_access_job(user_id, job_id)` provider must fail closed unless that mapping is configured; it must never trust a model-supplied user ID.

## Verification

The added dashboard tests use an in-memory SQLite/D1-compatible test double and synthetic JWT keys. They cover exact job lookup, process-action restriction, malformed IDs, payload-field redaction, and allow-listed versus unlisted service-token identities. No Cloudflare account, Drive, secrets, staging deployment, or real media is used.

## Release boundary

This code is proposed for the existing staging branch only. It has not been deployed, merged, or connected to LibreChat. Deployment, Cloudflare Access changes, credentials, and production exposure require separate explicit approval.

## Verification checkpoint

GitHub Actions run 51532926610 completed successfully on commit `ab46ce92816de95f2e6525c6509475e232c1a766`. The full Bridge test workflow passed, including Worker syntax, all Worker/recovery/dashboard tests, D1 recovery preflight, staging inventory/queue safety tests, and Bridge Agent tests. This is synthetic/in-memory verification only; it does not mean the endpoint is deployed.

## Server-to-server MCP authentication

The Bridge dashboard JWT validator supports two explicitly allow-listed identity types:
- interactive identities whose verified JWT email is in `CF_ACCESS_ALLOWED_EMAILS`;
- service-token identities whose verified JWT has `type: "app"`, an empty `sub`, and a `common_name` exactly present in `CF_ACCESS_ALLOWED_SERVICE_TOKEN_IDS`.

The MCP provider sends the Cloudflare Access service-token Client ID and Client Secret as request headers. Cloudflare validates them and supplies the signed JWT. The Bridge Worker then validates its signature, issuer, audience, expiry, and exact service-token Client ID allow-list. The Client Secret remains only in the adapter host's secret store. Do not allow-list every service token; configure only the dedicated AUTOCLIP adapter's Client ID after explicit approval.
