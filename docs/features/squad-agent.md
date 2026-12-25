# Native Squad agent access

The native client sends a POST to `/auth/squad-agent/challenge` and
`/auth/squad-agent/exchange` over HTTPS. Use the existing Auth upstream.
Only these two method and path pairs are public. They remain rate limited.
No new browser origin is needed. Agents omit cookies, tenant headers,
API keys and bearer tokens.

[Auth](https://github.com/hyperme-sh/auth-service/issues/173) checks the
delegation, verifies the signed challenge and consumes the Storage replay.
The credential is scoped to that agent and forum. It grants no general
Edge access. See [the browser contract](s3rch-browser.md) for PKCE clients.
