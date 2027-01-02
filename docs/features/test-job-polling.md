# TEST Host job polling

[Hypermesh design](https://github.com/hyperme-sh/docs/blob/main/design/v0-plus-design-paper.md)

A Host with a 45-second request timeout can send one `X-Hypermesh-Poll-Wait: 30`
header on a bodyless `GET /api/v1/hypermesh/agent/jobs`. Edge consumes the
header locally. The existing TEST lab flag and TEST issuer must both match.
The header grants no access and changes no job selection.

After a failed connection, the default delays are 1, 2, 4 and 4 seconds.
The fixed signal adds delays of 5, 6 and 6 seconds, allowing a final
connection near second 28. The reconnect window is 12 seconds by default
or 30 seconds with the signal, capped by the configured proxy timeout.
If the next full delay would reach or exceed the deadline and at least
two seconds remain, Edge shortens that wait to leave one second for a
connection. It checks the clock again after waiting. This adds no attempts
to the schedule and does not extend the window.
All retries share the existing per-client budget and five worker slots.
With the fixed signal, each connection attempt gets at most three seconds
and a connection timeout can use the remaining reconnect window. Without
the signal, a connection timeout ends recovery. Pool, read and write
timeouts, possible delivery and HTTP responses always end recovery.
Longer outages may still return 502.
