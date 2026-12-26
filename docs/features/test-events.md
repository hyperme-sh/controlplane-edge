# TEST static Events

[Service handoff](https://github.com/hyperme-sh/docs/blob/main/architecture/delivery-shapes.md)
and [TEST VM scenarios](https://github.com/hyperme-sh/spanopticon/pull/262).

Only the eight explicit browser POST paths from Events #122 are eligible.
The browser needs the corresponding family:operation scope and an enrolled
TEST identity. The exact TEST origin, TEST issuer, active tenant and
CPEDGE_S3RCH_TEST_EVENTS opt-in are mandatory. CPEDGE_STATIC_EVENTS_URL
selects the private Events upstream. The account lookup resolves only a synthetic destination for the signed-in principal. The signed webhook receive endpoint is
never routed. The existing bounded JSON path limits each body to 4096 bytes.
Do not enable until private service validation and isolated fixture transports
are configured. No change to payment sandbox activation.
