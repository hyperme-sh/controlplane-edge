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
