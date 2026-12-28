# Static s3r.ch browser traffic

Enable the product with the operator-owned tenant UUID in
`S3RCH_SPANOPTICON_TENANT_ID`. Configure the shared issuer and JWKS, include
`s3rch-web` in the edge Keycloak client and audience settings, and list only
the deployed origins in `CPEDGE_CORS_ORIGINS`. Use `https://test.s3r.ch` in TEST
and `https://s3r.ch,https://www.s3r.ch` in production alongside existing clients.

The edge checks the verified access token's issuer, audience, client, subject,
expiry, principal, current signing key and route scope. It writes the configured
tenant upstream. Missing or conflicting bindings are refused. Send a bearer
token without cookies or a tenant header. The credential-source endpoint,
service replay journal and direct vault records stay private.

Storage payload GET and PUT require `storage:media:payload:read` and
`storage:media:payload:write`. Observation, retirement and allocation each
require their own scope. The shared storage limits apply to payloads and
administrative bodies. A wrap is limited to 64 KiB and ciphertext to 64 MiB.
ACL and Storage still enforce current resource authority.

See the [browser contract](https://github.com/hyperme-sh/spanopticon/issues/242)
and [delivery order](https://github.com/hyperme-sh/docs/blob/main/architecture/delivery-shapes.md).

## Public feeds

Edge exposes no public feed proxy. The [static client](https://github.com/FyberLabs/s3r.ch/blob/master/lib/feed-gateway.ts)
accepts optional HTTPS endpoints on a different origin, without embedded
credentials, a query or a fragment. Leave them unset unless the operator
provides the corresponding public service. Never send the signed browser
token or cookies to a feed provider.

| Operation | Source and fallback |
| --- | --- |
| Ingest, formerly `/api/ingest` | Direct public Bluesky reads or a selected pull relay where supported. `NEXT_PUBLIC_INGEST_URL` is optional for other submissions. Without a source, show submission failure. The Gun peer snapshot supplies published entries only. |
| Media, formerly `/api/feed/media` | Open the original attachment or stream. Set `NEXT_PUBLIC_FEED_MEDIA_URL` only for optional inline previews and playback. |
| Conversation, formerly `/api/feed/conversation` | Keep the published feed item visible. Full threads require `NEXT_PUBLIC_CONVERSATION_URL`. A missing or failed endpoint leaves the conversation unavailable. |
| Live directory, formerly `/api/live` | Use `NEXT_PUBLIC_LIVE_URL` if available. Otherwise report the source unavailable and let old entries expire. A feed snapshot cannot establish that a stream is live. |

The peer publishes `/feed-cache/snapshot.json` separately. No feed operation
requires Edge to retrieve caller-supplied URLs. Keep these optional features
unavailable when their providers fail. A future public proxy would need
specific upstreams, address checks, redirect refusal, bounded reads,
content validation and origin restrictions before activation.

### Browser lookup decision

On 2026-12-25, [headless Chrome in CI](https://github.com/hyperme-sh/spanopticon/actions/runs/51859703415)
made the initial public requests from isolated documents at each of
`https://s3r.ch`, `https://www.s3r.ch` and `https://test.s3r.ch`. Results
matched across all three origins.

| Lookup | Response | Decision |
| --- | --- | --- |
| Ethereum ENS and Polygon UNS | Both reverse lookups returned readable RPC results for the zero address. | Keep direct RPC and client-side forward verification. |
| Lens | Readable owned-account response. | Keep direct GraphQL. |
| Farcaster and RSS3 | DNS lookup failed for `hub.pinata.cloud` and `gi.rss3.io`. CORS could not be evaluated. | Omit missing indicators. A gateway cannot repair provider DNS. |
| MCP registry | The official registry returned the requested public server entry. | Read the catalog directly. Do not connect to listed servers during discovery. |

These observations describe browser transport at the time of the check.
They confer no authority over an identity, service or tool. A later provider
or CORS failure should hide only the affected optional result.

## Production SEA enrollment

Before a browser has a SEA identity, Edge forwards only the two production
enrollment POSTs under `/auth/sea/` (challenge and complete) to Auth.
Auth validates the enrollment audience and proof. The two production sites
use bearer-only CORS. Cookies and tenant selectors are refused.
The two endpoints share two concurrent slots before authentication. Edge
accepts at most 16 KiB of uncompressed JSON within 1.5 seconds per request.

## Browser attestation and TEST sandbox

A signed-in s3r.ch browser can POST to `/api/v1/oracles/v0/attest` with
`oracles:attest`. The edge supplies the deployment tenant. Do not send
`X-Tenant-ID`, an API key, or cookies. Oracle observations are stateless.

Paid access is restricted to the TEST VM sandbox. Keep
`CPEDGE_S3RCH_TEST_PAID_ACCESS` off unless the upstream is the TEST mock
service with seeded fixtures. The edge requires the TEST controlplane issuer
and exactly `https://test.s3r.ch` as the origin. The POST paths
`/api/v1/payments/v0/intent` and `/api/v1/payments/v0/receipt` require
`payments:sandbox:intent` and `payments:sandbox:receipt` respectively.
Browser requests to these three endpoints share the JSON upload capacity
limits (two per tenant, eight total), a 16 KiB body cap and a 1.5 second
read deadline. No other payment route gains browser authority. Do not use live settlement,
wallets or real funds. Service authorization and upstream verification still
apply independently. Neither path grants access by itself.

Signed Squad creation and owner rotation use POST on
`/api/v1/acl/sociacl/statements/{scope}/create` and `/rotate`.
Both require the browser credential and `acl:statements:write`. The normal
70,000-byte JSON limit and tenant capacity apply. ACL verifies the grant,
ownership records and chain. Neither operation is a delegation or API key route.

Only the TEST issuer and https://test.s3r.ch can use the static Squad owner browser routes for challenge, submit, bot binding, forum tasks, control and task status. Edge supplies the tenant. Plane independently validates membership and ownership.
