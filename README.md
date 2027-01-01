# Controlplane edge

`controlplane-edge` 0.2.5 is the HTTP edge for the Hypermesh control plane. It authenticates callers, binds each request to a tenant, and reverse-proxies existing service prefixes. It also publishes one aggregated OpenAPI document, a GraphQL API, and an optional ContractEcho gRPC service. Generated gRPC modules come from the pinned `controlplane-proto` package. Product prefix declarations live in `src/controlplane_edge/product_routes.json`.

See [native Squad agent access](docs/features/squad-agent.md) for the two pre-session requests.

For TEST lab recovery, Edge forwards `POST /api/v1/hypermesh/agent/test-lab-maintenance` to Plane with the original body and `X-Tenant-ID`. Plane verifies the signature before reserving or releasing a shared host slot. As with the signed lab controller POST, Edge skips browser authentication only when `CPEDGE_TEST_LAB_CONTROLLER=true` and `KEYCLOAK_ISSUER=https://auth.test.hyperme.sh/realms/controlplane`.

During TEST Plane replacement, Edge can retry a failed connection for a bodyless
`GET /api/v1/hypermesh/agent/jobs` under the same two TEST settings.
The default reconnect window is twelve seconds. [Hosts with longer timeouts](docs/features/test-job-polling.md)
can request thirty seconds. The configured proxy timeout caps both windows.
Only opted-in polls retry connection timeouts, with up to three seconds per
connection attempt. Read or write failures and HTTP responses end retries.
First attempts do not occupy retry slots. At most five polls per worker can
hold a slot after connection failure. Additional connection
attempts use a separate per-client budget at the configured gateway rate.
Polls outside either budget still get the original attempt. The Host keeps
its own handling of the final status.

For these TEST polls, a terminal 502 has one bounded warning reason.
`capacity` and `rate` identify the worker and client limits, `deadline`
and `attempts` identify reconnect exhaustion, `timeout` and `transport`
identify HTTP client errors, and `upstream` means the service replied 502.
These warnings contain no request data.

## Why

Hypermesh clients need one front door for the control plane: account and tenancy APIs, marketplace and payment calls, host-agent traffic, and public catalog reads. Each of those services keeps its own process and its own OpenAPI document. This package is the gateway that checks credentials once, forwards the call to the service that owns the path, and presents the combined HTTP surface to browsers, host agents, and integrators.

## How it works

`python -m controlplane_edge.main` listens on `HOST` and `PORT` (default `0.0.0.0:8000`) using edge's own FastAPI application. Startup opens no database, seeds no roles, and runs no migrations. Identity helpers come from the neutral identity package. Business operations use the configured owner HTTP APIs. The legacy application's unowned routes (including local roles, tenants and dashboard handlers) are no longer mounted; authenticated requests to an unowned path return 404. Tenant identity is bound to verified credentials, not looked up in a local database from the hostname.

Request handling:

1. Public paths are an explicit allowlist (health, docs, OpenAPI, login and refresh, the Stripe webhook, selected Hypermesh browse and host-agent routes, and `GET /graphql`). Everything else requires a credential.
2. Send either `Authorization: Bearer` or `X-Api-Key`. A request that carries both is rejected before either value is checked.
3. An API key is validated at `CPEDGE_API_KEYS_SERVICE_URL`, exchanged for a short-lived signed bearer, and removed. Upstream calls receive that bearer and the tenant id taken from the validated credential. `X-Tenant-ID` must match the tenant in the token. The current tenant claim is `https://spanopticon.dev/tenant_id`. When `tenant_id` is also present, the two values must be the same UUID.
4. Account-closure calls are limited to `POST /api/v1/me/account-closure`, `GET` and `POST /api/v1/operator/account-closures`, and `POST /api/v1/operator/account-closures/hold`. Those routes forward the original bearer and do not accept a caller-supplied tenant or actor claim. Paths under `/api/v1/internal/` are not gateway routes.
5. `/api/v1/operator/*` forwards to user-service, which enforces console/support authority and reads durable bans and audit records. The account-closure routes above retain their separate credential handling. A matched prefix is streamed to the configured upstream. The proxy forwards the caller’s cookies, preserves separate upstream `Set-Cookie` fields and does not store upstream cookies. Hop-by-hop headers are dropped. Opaque `hm_site_` tokens are forwarded only for the site-job, auditor-ticket, and grant methods that the upstream validates.
6. Card-checkout paths answer `410`. Lease payment is `POST /api/v1/payments/usdc/lease-payments` on payment-service.
7. Configured upstreams contribute their `/openapi.json` to `GET /v1/openapi.json` and `GET /v2/openapi.json` (Swagger UI at `/v1/docs` and `/v2/docs`). `GET /changelog/openapi` and `GET /changelog/openapi.md` diff those documents.
8. `POST /graphql` serves tenant users, marketplace listings, ACL policy rows, and AI token usage, plus the `runInference` mutation. Those fields forward the policy-selected bearer, including an exchanged API-key credential, to the user, marketplace, ACL, and AI services. `GET /graphql` is the playground.
9. With `CPEDGE_GRPC_ENABLED=true`, ContractEcho answers `EchoUser`, `EchoListing`, and `EchoTokenUsage` on `CPEDGE_GRPC_HOST`:`CPEDGE_GRPC_PORT` (default `127.0.0.1:50051`). Callers pass `authorization` and `x-tenant-id` metadata.

`CPEDGE_VERIFICATION_SERVICE_URL` adds the `/api/v1/verification` prefix to the proxy and to OpenAPI discovery. The exact POST routes under `/api/v1/verification/webhooks/sumsub/sandbox/` for `applicant-deleted` and `review-events` forward the raw body and signature headers under the anonymous rate limit. Verification authenticates the sandbox delivery. Internal erasure URLs are not routed. `EDGE_VERSIONS_ACCESS` controls `GET /versions`: `authenticated` (the default), `public`, or `off` (`404`, and upstream version probes are skipped). Set `off` on a production edge.

Deployment configuration can declare signed Payment deliveries in the `signed` array of `EDGE_OPERATOR_ROUTES_FILE` or `EDGE_OPERATOR_ROUTES_JSON`. Each entry supplies an exact `POST` path, a signature header ending in `-signature`, and a maximum body size up to 1 MiB. The edge forwards the original bytes and one signature under the anonymous rate limit with a five-second read timeout. Payment verifies the signature for its endpoint.

## Practical use

Install Python 3.13 and [uv](https://docs.astral.sh/uv/) 0.11.26. Runtime and development dependencies are public version-tagged git references under `github.com/hyperme-sh`; `uv sync --frozen` does not need a private credential.

```sh
git clone https://github.com/hyperme-sh/controlplane-edge.git
cd controlplane-edge
uv python install 3.13
uv sync --frozen
```

Point each `CPEDGE_*_SERVICE_URL` at its service owner. Unset services are omitted from the merged OpenAPI document; a proxied path whose URL is unset answers `503`. Edge needs no PostgreSQL or Redis setup. Owner services manage their own schema and startup. Keycloak bearer authentication requires both issuer and JWKS settings. Edge can also authenticate signed tenant sessions and API-key exchange tokens.

```sh
export KEYCLOAK_JWKS_URL=https://id.example/realms/controlplane/protocol/openid-connect/certs
export KEYCLOAK_ISSUER=https://id.example/realms/controlplane
export API_KEY_EXCHANGE_JWT_SECRET='replace-with-a-private-value'
export API_KEYS_INTERNAL_TOKEN='replace-with-a-private-value'
export CPEDGE_AUTH_SERVICE_URL=http://127.0.0.1:8001
export CPEDGE_USER_SERVICE_URL=http://127.0.0.1:8002
export CPEDGE_API_KEYS_SERVICE_URL=http://127.0.0.1:8003
export CPEDGE_PAYMENT_SERVICE_URL=http://127.0.0.1:8004
export CPEDGE_ACL_SERVICE_URL=http://127.0.0.1:8005
export CPEDGE_MARKETPLACE_SERVICE_URL=http://127.0.0.1:8006
export CPEDGE_AI_SERVICE_URL=http://127.0.0.1:8007
export CPEDGE_HYPERMESH_SERVICE_URL=http://127.0.0.1:8010
export CPEDGE_CORS_ORIGINS=http://localhost:3000
export EDGE_VERSIONS_ACCESS=off
export HOST=127.0.0.1
export PORT=8000
uv run python -m controlplane_edge.main
```

Empty `API_KEY_EXCHANGE_JWT_SECRET` and `API_KEYS_INTERNAL_TOKEN` values, and the published development defaults, are rejected. API-key exchange stays disabled until both are private values and `CPEDGE_API_KEYS_SERVICE_URL` is set.

```sh
curl -sS "http://127.0.0.1:8000/api/v1/health"
curl -sS "http://127.0.0.1:8000/v1/openapi.json" | head
curl -sS "http://127.0.0.1:8000/api/v1/hypermesh/catalog"
```

The same `CPEDGE_` names accept an unprefixed alias for several services (`AUTH_SERVICE_URL`, `USER_SERVICE_URL`, `HYPERMESH_SERVICE_URL`, and the other aliases on `OpenAPIAggregationSettings`). Gateway defaults include `CPEDGE_RATE_LIMIT_PER_MINUTE=600`, `CPEDGE_PROXY_TIMEOUT_S=30`, and `CPEDGE_EDGE_PROXY=true`.

When Edge runs behind HAProxy, set `CPEDGE_TRUSTED_PROXY_CIDRS` to a comma-separated list of the immediate HAProxy source IP addresses or CIDRs that contain only trusted proxy addresses. The default is empty. HAProxy must replace client-supplied `X-Forwarded-For`, `X-Forwarded-Proto`, and `X-Forwarded-Host` with single values. Edge uses the socket peer and request transport for direct callers and strips incoming forwarding metadata from them. `X-Tenant-ID` keeps its credential binding. With a custom ASGI server command, turn off server-side proxy-header rewriting so Edge can verify the actual socket peer.

## How Hypermesh uses it

This process is the control-plane HTTP front for lease, host, and renter traffic. Renters send paid prompts to `hypermesh-gateway` on its own hostname. The aggregated OpenAPI document includes that service. The reverse proxy has no route to it, so a paid ticket keeps working while the control plane is down. The orchestrator is served on its own hostname as well.

| Caller | Traffic | Where it goes |
| --- | --- | --- |
| Public site and renters browsing | Anonymous `GET` of `/api/v1/hypermesh/catalog`, `/classes`, `/nodes`, `/ready`, `/network-health`, `/pricing/transparency`, `/public/host-installation`, and `/public/host-releases/{test\|prod}` plus the published metadata and installer names | `hypermesh-service` (`CPEDGE_HYPERMESH_SERVICE_URL`) |
| Hosts | Exact enroll, heartbeat, onboarding, certification, identity bind and token, tunnel, scorecard, job, and update calls. The body carries a one-time enroll token, or the request carries the device bearer. | `hypermesh-service`. `POST /api/v1/aiuditor/machine/renew` goes to AIuditor. |
| Renters paying for a lease | `POST /api/v1/payments/usdc/lease-payments` with a bearer or API key and a tenant binding | payment-service |
| Portal and operators | Users, groups, organizations, account closure, marketplace, ACL, and `/api/v1/ai/inference`, `/complete`, and `/usage` | The service that owns that prefix |
| Fleet measurements | Only `POST /api/v1/oracles/fleet/verify` accepts a Host machine bearer and tenant without a user session. Edge rate limits by client address and accepts up to 64 KiB of uncompressed JSON with a 1.5 second read timeout. | Oracles checks the tenant and asks Plane to validate the machine and active assignment before signing. |
| Site machines | Bearer values that start with `hm_site_` on the explicit site-job, auditor-ticket, and grant routes | `hypermesh-service` |

Anonymous host-release downloads admit the channel index and, under a published version directory, `release.json`, `platforms.json`, `checksums.txt` (and `.sig` / `.asc`), `bootstrap.py`, `hypermesh-release.pub`, and `hypermesh-agent` / `hypermesh-deploy` builds for `linux_arm64`, `linux_amd64`, and `darwin_arm64`. Other names and other methods stay on the authenticated path. Upstream `Cache-Control` and `Referrer-Policy` headers are passed through. `deploy/Dockerfile.host-downloads` is the image bridge that serves this public download surface.

Authenticated renter and operator calls use the same credential and tenant rules as the rest of the gateway. Lease creation and chat use those rules. Card checkout answers `410`. Public catalog, class, and node responses are the hypermesh-service lists of hardware classes with `public_sku=true`.

## Develop and test

From a checkout, with Python 3.13:

```sh
uv sync --frozen
bash scripts/check-package.sh
```

`scripts/check-package.sh` runs the suite from source, from a freshly installed wheel outside this checkout, and from a wheel rebuilt from the source distribution. Wheel bytes are checked against the source tree. HTTP upstreams are mocked. gRPC checks use a local server. These checks cover this package; they do not stand in for a live upstream or a deployment.

`bash scripts/check-package.sh --fixtures` repeats that run using the dependency wheels pinned by `tests_artifacts/dependencies/manifest.json`, still without private git credentials. The `user-service` 0.1.2 dev consumer is pinned at `@v0.1.2` in `pyproject.toml`; its qualified wheel omits unresolved private git edges until user-service finishes tag migration.

Pull requests run `.github/workflows/preparation.yml`. Pushes to `main` run `.github/workflows/package.yml`. Public repositories use GitHub-hosted Ubuntu 24.04. Private repositories use the self-hosted `debrunner` runners. Release mechanics are in [docs/releasing.md](docs/releasing.md). Compatibility rules for the shared line are in [docs/release-policy.md](docs/release-policy.md).

## Release and versioning

Package `controlplane-edge` is **0.2.5** on release line **0.2** (`pyproject.toml`). Version 0.2 rejects any token that still carries `https://panopticon.dev/tenant_id`, including tokens that also carry the current claim. Reconfigure issuers and require fresh tokens before upgrading. Main validation keeps tested artifacts and does not create tags or GitHub releases. Stable publication uses a `vMAJOR.MINOR.PATCH` tag and is described in [docs/releasing.md](docs/releasing.md).

## License

Apache License 2.0. See [LICENSE](LICENSE).

### Optional access events

`CPEDGE_API_ACCESS_EVENTS=true` requires `CPEDGE_EVENTS_URL` (events owner's base URL) and `CPEDGE_EVENTS_TOKEN` (a producer credential bound to `controlplane-edge`). Startup rejects missing configuration. Install the owner's `gateway_api_access_v1` contract before enabling delivery. Edge sends tenant-bound successful API/GraphQL access events to `/events`, with a matching idempotency key and event identity. Unscoped requests produce no tenant event. The payload contains only method, path and a generated trace identity, never queries, bodies or credentials. Delivery is best effort with a bounded queue and timeout; failures and queue overflow are logged. This is telemetry, not a durable audit log. It does not write a local outbox.

Canonical scope discovery and checks at `/api/v1/authority/*` and public
`/api/v1/networks/*` forward to User, which owns all current network/tenant/org
facts. A verified issuer identity can discover its contexts without an implicit
tenant; a caller-supplied tenant header cannot provide one. User still enforces
current subject authority. Private network/organization scope-check routes remain
under `/api/v1/internal/*` and are never exposed by Edge.

## Moving TEST runtime

Main qualification builds the stateless service image from the exact tested Edge
wheel. Its private runtime dependencies are the same digest-verified exact-source
wheel fixtures used by package qualification; public dependencies come from the
frozen runtime lock with required hashes. No Git credential enters the container
build. Both stages use Alpine so the installed native extensions match the final
runtime. The final image runs as a non-root user with no database or migration
startup. CI checks gRPC and the system CA store with networking disabled and a
read-only filesystem.

Successful current-main pushes advance `ghcr.io/hyperme-sh/controlplane-edge:latest`.
PR checks build and exercise a local image without publishing. Manual workflow
runs also stop before TEST publication. Revision/wheel labels and context digests
record provenance; they do not require pinning running services. Superseded builds
cannot advance `latest`. This is qualification and registry publication on main,
not a production deployment. Infra owns TEST Compose pulls and live acceptance;
no TEST fixture reset or reseeding is involved.

### Tenant object storage

`CPEDGE_STORAGE_SERVICE_URL` routes `/api/v1/storage/media`, `/api/v1/storage/allocations`, `/api/v1/storage/objects`, `/api/v1/storage/records` and
`/api/v1/storage/tenant` to Spanopticon's storage-only process. An unset owner
returns 503; anonymous requests still fail authentication. The old
`/api/v1/storage/configure` and other retired monolith paths are not restored.
The storage process verifies operation scopes/current tenant administration.
Existing API-key exchange strips the raw key and forwards its bounded signed
bearer with the credential's tenant, preserving binary bodies and response
streaming. Storage is not added to OpenAPI discovery because its current process
does not expose an OpenAPI endpoint.

Storage bodies require one numeric Content-Length (empty GET/HEAD/DELETE may
omit it). Object PUTs allow at most 64 MiB; named record PUTs allow 8 MiB; administration
bodies allow 8 KiB. Record writes require `storage:records:write`, separately
from `storage:objects:write`. Conditional request headers and response ETags pass
through so callers can detect conflicting cache updates.
The proxy rejects compressed, oversized and length-mismatched bodies, limits
buffered storage requests to eight per worker, limits body reads to 30 seconds,
and limits the queue/read/upstream phase to 120 seconds. Tenant configuration
and deployment remain operator-owned; this setting does not provision storage.

The storage owner also accepts consume-only challenge replay calls at
`POST /api/v1/storage/replays/{namespace}/{nonce}`. Edge requires an exchanged
API-key session with `storage:replays:consume`, an empty body and one canonical
`X-Replay-Expires-At` Unix-seconds header. Other methods, mutable cache/object
scopes and ambiguous body/expiry headers are refused before forwarding. The
storage owner enforces expiry, atomic replay rejection and tenant isolation.
This route does not grant or provision an issuer credential.

### Visor bot credentials

The edge forwards scoped `hm_bot_` bearers only on POST requests to
`/api/v1/hypermesh/bots/{UUID}/agent/heartbeat`, `/claim`, and `/complete`, with
a valid tenant header and the proxy enabled. It does not manufacture JWT claims
or authenticate the bot itself. Hypermesh Plane checks the credential hash,
tenant/bot binding, revocation and assignment on each request. The client-address rate
limit is independent of the unverified tenant header, and upstream response
status remains intact. Bot enrollment, listing,
assignment, control and task dispatch still require a verified owner session;
a bot bearer cannot call those operations or host/service routes.
Private media metadata uses `/api/v1/storage/records/media/{name}` and the
`storage:media:write` upload scope. The edge rejects cache/object credentials
before buffering a media record, preserving the existing 8 MiB record limit,
tenant capacity, conditional headers, and bounded exchanged token. The storage
owner enforces method-specific media scopes for reads, writes, and deletion.

### Startup credential validation

Before opening the publisher, gRPC listener or HTTP client, the edge calls the
shared API settings guard. Exchange secrets and API-keys internal tokens must be
distinct non-default values of at least 32 characters, including any optional
`_PREVIOUS` values. Identity accepts current and previous verification values
while minting with the current one. Invalid settings abort startup with names
only. Laptop/test environments explicitly opt out using
`EDGE_SECRETS_REQUIRED=false`; strict validation is the default.

## Experiment record scopes

The `storage/records/experiments` namespace requires an exact audience and
operation scope before proxying or consuming an upload. Read-only cache aliases
use `storage:experiments:{s3rch|hypermesh|portal}:cache:read`. Outboxes use separate
`storage:experiments:{audience}:outbox:read` and `:write` scopes. Cache writes and
outbox DELETE are refused. Outbox PUT is limited to 64 KiB; generic record and
media credentials cannot reserve its upload slots. Core remains authoritative
for the signed tenant, conditional update, revocation and retention behavior.
Existing generic record, object, media and replay paths retain their contracts.

### Signed statement source

The same bounded transport covers private ACL delegation snapshot/append paths
under `/api/v1/acl/sociacl/delegations/{scope}/`. These require separate
`acl:delegations:read` or `acl:delegations:write` service-key scopes; statement
permissions do not authorize delegation operations. Both collections share the
global and per-tenant worker budgets, body limits, canonical-path restrictions
and API-key exchange. This does not provision an ACL delegation store or key.

The private ACL statement snapshot/append paths require an exchanged service key
with `acl:statements:read` or `acl:statements:write`, respectively. The edge
rejects unsupported paths and methods before reading a body. JSON requests are
limited to 70,000 bytes and a 1.5-second body deadline, with two outstanding
requests per tenant and eight globally. Capacity remains reserved until response
cleanup; the ACL owner separately checks the configured subject/scope binding
and the atomic append deadline. Oversized, compressed and ambiguous bodies are
rejected before forwarding.

The statement routes under `/api/v1/acl/sociacl/statements/{scope}/` also forward
`POST owner-chain-floor-read` and `POST owner-chain-floors-read` with
`acl:statements:read`, and `POST owner-chain-floor-advance` and
`POST owner-chain-floors-advance` with `acl:statements:write`. The JSON body
limit is 2 KiB for a single floor and 192 KiB for a batch, matching ACL.
These operations use the same exchanged key, tenant binding, body deadline
and capacity limits. ACL owns the floor state and validates each request.

The TEST s3r.ch exchange uses `POST owner-chain-resolve` on
`s3rch-forum-agent` with the dedicated `acl:statements:resolve-owner-chain`
scope and a 2 KiB body limit. Edge applies the same tenant and capacity
checks. ACL reads, validates, advances, and reads back the floor in one
protected transaction.

The `s3rch-forum-agent` statement scope forwards `POST test-signup`,
`POST test-squad-controller` and `POST test-squad-retirement` with the
`acl:statements:test-signup` service-key scope. The JSON body limit is 4 KiB.
ACL independently requires the tenant and subject to match its TEST signup
binding.

## Publication preparation

Package and image qualification use fresh home, cache and project environments
without inherited credentials. PR checks preserve the recorded dependency
fixtures and authorization coverage; main checks public source dependencies.
Build outputs stay within the job, with no Actions uploads. Existing GHCR
`runtime:latest` publication remains moving; integration/e2e remains nightly.

`CPEDGE_NIGHTLY_RUN_CONFIG` enables independent owner `edge` admission for
Auth `/auth/me`, tenant switching, and the existing exact device-transfer routes.
It uses the shared identity transport and the public TEST API origin, with
independent owner/controller keys and declared scopes. All protected work returns
before completion; missing or unknown owner replies retain pending authority.
The controller endpoint is `POST /api/v1/internal/nightly-run`. Only an admitted
request forwards `X-Nightly-Run-Grant`; the pairing proxy retains its existing
capability, scope, origin and input restrictions. Signed Auth registry and ACL
controller commands have exact bounded proxy paths, with authentication performed
by their owning service. They cannot dispatch general browser operations.
Development decode-only authentication refuses run-bound or managed subjects.
Configuration remains absent by default and grants no paid-router authority.

Standalone wheel consumers use the qualified graph bundled in the source archive:
`bash scripts/install-qualified.sh /path/to/venv/bin/python /path/to/application.whl`.
This verifies the private dependency manifest and wheel digests, then resolves the
application wheel with explicit audited artifact overrides. CI uses this installer
for external-wheel contracts; bare wheel installation without the qualified graph
is not the supported contract for independently advancing shared libraries.

## Container image selection

CI reviews reachable Git source history. The standalone workflow that scanned
retained GHCR images on pull requests and main pushes has been retired.
TEST publication advances the moving channel from the qualified current image.

Container builds and CI select images by version or channel tag. CI checks
Dockerfiles, Compose files, and workflow image declarations for digest selectors.
A resolved digest may be recorded as provenance.

The exact public recovery paths for `hyperme.sh` and `s3r.ch` are
`GET /api/v1/acl/networks/{network}/recovery` and
`PUT /api/v1/acl/networks/{network}/genesis`. Edge obtains the founding
public key from the configured ACL owner and verifies the signed genesis
before forwarding it. A cancel on the authenticated records endpoint passes
the caller's bearer to ACL for its live User authority check.

See [static browser access](docs/features/s3rch-browser.md) for s3r.ch tenant binding and CORS.

The publisher reuses an existing Git version on retry and fills missing registry
copies from the checked local archive. Both latest aliases use that archive.
First-party digest differences do not block publication. Registry
read and write failures still fail the job.

Package versions use `MAJOR.MINOR.PATCH`. A PR may change the major or minor.
Main allocates the next patch automatically.

### TEST tenant selection diagnostics

For the TEST controlplane issuer, correlate a failed Payment owner step with
Edge logs for that UTC interval. On `POST /auth/switch-tenant`, a
`TEST tenant switch rejected` warning identifies the local rejection category.
For example, `missing-audience` means the validator required an audience that
was absent, while `audience` means audience validation failed. The warning
contains no token, subject, claim values or exception message. The HTTP 401
response is unchanged. Check Auth logs separately for forwarded requests.

In TEST, `CPEDGE_TEST_LAB_CONTROLLER=true` and the TEST realm issuer route
POST requests for `/api/v1/hypermesh/agent/test-lab-controller` and
`/api/v1/hypermesh/agent/enroll/{device_id}` to Plane for authentication.
The [Plane contract](https://github.com/hyperme-sh/plane/blob/main/docs/features/host-setup.md)
uses controller signatures and single-device enrollment grants respectively.
Browser and general device management routes retain their normal authentication.

### Isolated AIuditor sessions

Configure `CPEDGE_AIUDITOR_SESSION_KEY` with a dedicated random key shared
only with AIuditor (its `API_KEY_EXCHANGE_JWT_SECRET`). For that upstream
Edge verifies tenant and API-key exchange tokens before signing the same
claims, including the original expiration, under the dedicated key. Other
services continue to use the issuer key. Omit the setting for deployments
that have not switched to isolated verification.

See [operator session configuration](docs/features/aiuditor-sessions.md) for rollout and rotation.
