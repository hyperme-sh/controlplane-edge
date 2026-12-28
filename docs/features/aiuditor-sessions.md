# AIuditor operator sessions

The [control plane](https://github.com/hyperme-sh/docs/blob/main/public-bundle/control-plane.md)
routes operator requests through Edge. Set `CPEDGE_AIUDITOR_SESSION_KEY`
only on Edge and supply the same dedicated random value to AIuditor as
`API_KEY_EXCHANGE_JWT_SECRET`. Keep the issuer key off AIuditor.

After normal API-key exchange or tenant authentication, Edge verifies the
bearer with the identity library. For the AIuditor upstream only, it signs
the original claims with the dedicated key. Tenant, scope, subject and
expiration stay unchanged. Edge rejects a bearer signed with the operator
key. The operator can issue tokens in its own trust domain, so never reuse
this key on other services. This does not change Plane's internal credential.

Roll out a translation-capable Edge before switching keys. Change both ends
together on rotation. A mismatched pair causes tenant requests to fail.

Verified Keycloak access tokens retain their original issuer and signature.
Only the two internal session issuers participate in translation.
