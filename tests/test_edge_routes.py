"""Prefix matching for the gateway edge cutover (no HTTP)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from controlplane_edge.edge_routes import (
    LOCKED_MONOLITH_CHECKOUT_PREFIXES,
    MONOLITH_COMPAT_PREFIXES,
    match_edge_route,
    path_matches_prefix,
)


@pytest.mark.parametrize(
    ("path", "prefix", "expected"),
    [
        ("/api/v1/users", "/api/v1/users", True),
        ("/api/v1/users/", "/api/v1/users", True),
        ("/api/v1/users/abc", "/api/v1/users", True),
        ("/api/v1/users-export", "/api/v1/users", False),
        ("/api/v1/ai/inference", "/api/v1/ai/inference", True),
        ("/api/v1/ai/models", "/api/v1/ai/inference", False),
        ("/auth/login", "/auth", True),
        ("/authorize", "/auth", False),
        ("/api/v1/operator-export", "/api/v1/operator", False),
        ("/api/v1/operator/audit", "/api/v1/operator", True),
    ],
)
def test_path_matches_prefix_boundary(path: str, prefix: str, expected: bool) -> None:
    assert path_matches_prefix(path, prefix) is expected


def _urls(**overrides: str | None) -> SimpleNamespace:
    base = dict(
        storage_service_url=None,
        auth_service_url=None,
        user_service_url=None,
        payment_service_url=None,
        acl_service_url=None,
        marketplace_service_url=None,
        ai_service_url=None,
        api_keys_service_url=None,
        template_service_url=None,
        hypermesh_service_url=None,
        hypermesh_gateway_service_url=None,
        aiuditor_service_url=None,
        turn_service_url=None,
        oracles_service_url=None,
        payments_service_url=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_extracted_prefixes_match_configured_upstreams() -> None:
    settings = _urls(
        auth_service_url="http://auth.example",
        user_service_url="http://user.example",
        payment_service_url="http://pay.example",
        acl_service_url="http://acl.example",
        marketplace_service_url="http://mkt.example",
        ai_service_url="http://ai.example",
        api_keys_service_url="http://keys.example",
        template_service_url="http://tpl.example",
        hypermesh_service_url="http://hm.example",
        hypermesh_gateway_service_url="http://hmr.example",
        aiuditor_service_url="http://aiuditor.example",
        turn_service_url="http://turn.example",
        oracles_service_url="http://oracles.example",
        payments_service_url="http://payments.example",
    )
    cases = {
        "/auth/me": ("auth", "http://auth.example"),
        "/api/v1/users": ("user", "http://user.example"),
        "/api/v1/operator/directory/users": ("user", "http://user.example"),
        "/api/v1/operator/audit": ("user", "http://user.example"),
        "/api/v1/users/11111111-1111-1111-1111-111111111111/assign_role": (
            "user",
            "http://user.example",
        ),
        "/api/v1/groups": ("user", "http://user.example"),
        "/api/v1/organizations/abc": ("user", "http://user.example"),
        "/api/v1/acl/policies": ("acl", "http://acl.example"),
        "/api/v1/acl/sociacl/shares": ("acl", "http://acl.example"),
        "/api/v1/payments/billing-records": ("payment", "http://pay.example"),
        "/api/v1/payments/v0/intent": ("payments", "http://payments.example"),
        "/api/v1/payments/v0/receipt": ("payments", "http://payments.example"),
        "/api/v1/budgets": ("payment", "http://pay.example"),
        "/api/v1/marketplace/listings": ("marketplace", "http://mkt.example"),
        "/api/v1/ai/inference": ("ai", "http://ai.example"),
        "/api/v1/ai/complete": ("ai", "http://ai.example"),
        "/api/v1/ai/usage/history": ("ai", "http://ai.example"),
        "/api/v1/api-keys": ("api_keys", "http://keys.example"),
        "/api/v1/samples": ("template", "http://tpl.example"),
        "/api/v1/turn/allocate": ("turn", "http://turn.example"),
        "/api/v1/oracles/v0/attest": ("oracles", "http://oracles.example"),
        "/api/v1/aiuditor/connections": ("aiuditor", "http://aiuditor.example"),
        "/api/v1/aiuditor/catalog": ("aiuditor", "http://aiuditor.example"),
        "/api/v1/aiuditor/catalog/cccccccc-cccc-4ccc-8ccc-cccccccccc01/allocate": (
            "aiuditor",
            "http://aiuditor.example",
        ),
        "/api/v1/aiuditor/contracts/eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee/grant": (
            "aiuditor",
            "http://aiuditor.example",
        ),
        "/api/v1/hypermesh/leases": ("hypermesh", "http://hm.example"),
        "/api/v1/hypermesh/site/jobs": ("hypermesh", "http://hm.example"),
        "/api/v1/hypermesh/site/devices/a6400000-0640-4000-8000-000000000001": (
            "hypermesh",
            "http://hm.example",
        ),
        "/api/v1/auditor/v0/tickets": ("hypermesh", "http://hm.example"),
        "/api/v1/grants/v0/grants": ("hypermesh", "http://hm.example"),
    }
    for path, (service_id, base) in cases.items():
        match = match_edge_route(path, settings)
        assert match is not None, path
        assert match.service_id == service_id
        assert match.base_url == base


def test_hypermesh_gateway_is_never_proxied() -> None:
    """The prompt chokepoint must not depend on this control plane being up.

    Configuring its URL is for merging its spec into /openapi.json, not for
    forwarding renter traffic through here.
    """

    settings = _urls(
        hypermesh_service_url="http://hm.example",
        hypermesh_gateway_service_url="http://hmr.example",
    )
    for path in (
        "/api/v1/hypermesh-gateway",
        "/api/v1/hypermesh-gateway/v1/chat/completions",
        "/api/v1/hypermesh-gateway/v1/ir/receipts",
        "/api/v1/hypermesh-gateway/tunnels/apply",
    ):
        assert match_edge_route(path, settings) is None, path


def test_aiuditor_does_not_wrap_sibling_products() -> None:
    """TURN / oracles / payments stay on their prefixes. Catalog is AIuditor."""

    settings = _urls(
        aiuditor_service_url="http://aiuditor.example",
        turn_service_url="http://turn.example",
        oracles_service_url="http://oracles.example",
        payments_service_url="http://payments.example",
    )
    siblings = {
        "/api/v1/turn/allocate": "turn",
        "/api/v1/oracles/v0/attest": "oracles",
        "/api/v1/payments/v0/intent": "payments",
        "/api/v1/payments/v0/receipt": "payments",
    }
    for path, service_id in siblings.items():
        match = match_edge_route(path, settings)
        assert match is not None, path
        assert match.service_id == service_id
        assert match.service_id != "aiuditor"
    catalog = match_edge_route("/api/v1/aiuditor/catalog", settings)
    assert catalog is not None
    assert catalog.service_id == "aiuditor"


def test_aiuditor_prefix_does_not_steal_site_inbox() -> None:
    """/api/v1/auditor is fyber.auditor on hypermesh. /api/v1/aiuditor is AIuditor."""

    settings = _urls(
        hypermesh_service_url="http://hm.example",
        aiuditor_service_url="http://aiuditor.example",
    )
    inbox = match_edge_route("/api/v1/auditor/v0/tickets", settings)
    assert inbox is not None
    assert inbox.service_id == "hypermesh"
    grant = match_edge_route("/api/v1/aiuditor/connections", settings)
    assert grant is not None
    assert grant.service_id == "aiuditor"


def test_monolith_leftovers_are_not_proxied() -> None:
    settings = _urls(
        user_service_url="http://user.example",
        ai_service_url="http://ai.example",
        payment_service_url="http://pay.example",
    )
    leftovers = [
        "/api/v1/tenants",
        "/api/v1/tenants/11111111-1111-1111-1111-111111111111",
        "/api/v1/roles/",
        "/api/v1/account/me",
        "/api/v1/dashboard",
        "/api/v1/app_configuration",
        "/api/v1/billing",
        "/api/v1/products",
        "/api/v1/invoices",
        "/api/v1/ai/set_model_preference/llama",
        "/api/v1/ai/models",
        "/api/v1/ai/ask",
        "/api/v1/health",
        "/api/v1/internal/validate",
    ]
    for path in leftovers:
        assert match_edge_route(path, settings) is None, path


def test_compat_prefixes_are_not_edge_owned() -> None:
    for leftover in MONOLITH_COMPAT_PREFIXES:
        assert match_edge_route(leftover) is None, leftover


def test_locked_checkout_prefixes_are_not_proxied() -> None:
    settings = _urls(payment_service_url="http://pay.example")
    for prefix in LOCKED_MONOLITH_CHECKOUT_PREFIXES:
        assert match_edge_route(prefix, settings) is None


def test_product_route_manifests_keep_existing_prefixes():
    import json
    from pathlib import Path
    from controlplane_edge import edge_routes
    from controlplane_edge.product_route_extensions import product_manifests

    bundle = product_manifests()
    declarations = {entry['prefix']:(entry['service_id'], entry['url_attr'])
                    for product in bundle.values() for entry in product['edge_routes']}
    routes = {route.prefix:(route.service_id, route.url_attr) for route in edge_routes.edge_routes_tuple()}
    assert declarations.items() <= routes.items()
    for prefix in ('/api/v1/hypermesh', '/api/v1/auditor', '/api/v1/grants'):
        assert declarations[prefix] == ('hypermesh', 'hypermesh_service_url')
    assert bundle['hypermesh-gateway']['edge_routes'] == []


def test_product_manifest_cannot_claim_another_service(monkeypatch):
    from controlplane_edge import edge_routes
    from controlplane_edge.product_route_extensions import merged_product_manifests

    def _bad_manifest(_frag_env: str):
        bundle = merged_product_manifests("")
        bundle["hypermesh"]["edge_routes"][0]["service_id"] = "user"
        return bundle

    monkeypatch.setattr(edge_routes, "merged_product_manifests", _bad_manifest)
    edge_routes._product_routes.cache_clear()
    with pytest.raises(ValueError, match="owner service"):
        edge_routes._product_routes("", "")


def test_pack_product_routes_match_when_fragment_configured(monkeypatch) -> None:
    import json
    from pathlib import Path

    fixtures = Path(__file__).with_name("fixtures")
    monkeypatch.setenv(
        "CONTROLPLANE_EDGE_PRODUCT_ROUTE_FRAGMENTS",
        json.dumps([str(fixtures / "pack_product_routes.fragment.json")]),
    )
    monkeypatch.setenv(
        "CONTROLPLANE_EDGE_PRODUCT_URL_BINDINGS",
        str(fixtures / "pack_product_url_bindings.json"),
    )
    from controlplane_edge import edge_routes
    from controlplane_edge.product_route_extensions import merged_product_manifests

    edge_routes._product_routes.cache_clear()
    merged_product_manifests.cache_clear()
    settings = _urls()
    settings.tenant_example_service_url = None
    monkeypatch.setenv("CPEDGE_TENANT_EXAMPLE_SERVICE_URL", "http://example-product.test")
    match = edge_routes.match_edge_route("/api/v1/example-product/widgets", settings)
    assert match is not None
    assert match.service_id == "tenant_example"
    assert match.base_url == "http://example-product.test"


def test_portal_controls_uses_user_service() -> None:
    match = match_edge_route("/api/v1/me/portal-controls", _urls(user_service_url="http://user.example"))
    assert match is not None
    assert match.service_id == "user"
    assert match.base_url == "http://user.example"


def test_verification_route_is_optional_and_internal_erasure_not_exposed():
    from controlplane_edge.aggregation_settings import OpenAPIAggregationSettings
    settings = OpenAPIAggregationSettings(CPEDGE_VERIFICATION_SERVICE_URL="https://verification.test")
    match = match_edge_route("/api/v1/verification/onboarding", settings)
    assert match.service_id == "verification"
    assert match.base_url == "https://verification.test"
    assert match_edge_route("/internal/verification/erase", settings) is None
    assert match_edge_route("/api/v1/verification-extra", settings) is None
    assert ("verification", "https://verification.test") in settings.iter_remote_services()


def test_self_profile_route_is_narrow_and_user_owned():
    urls = _urls(user_service_url="http://user.example")
    match = match_edge_route("/api/v1/me/profile", urls)
    assert match and match.service_id == "user"
    assert match.base_url == "http://user.example"
    assert match_edge_route("/api/v1/me/profiles", urls) is None
    assert match_edge_route("/api/v1/me/unrelated", urls) is None


@pytest.mark.parametrize('path',['/api/v1/storage/replays/'+'a'*64+'/'+'b'*64,'/api/v1/storage/records/cache/feed','/api/v1/storage/objects/'+'a'*64,'/api/v1/storage/tenant','/api/v1/storage/tenant/configure'])
def test_storage_routes_require_explicit_owner_configuration(path):
    missing=match_edge_route(path,_urls())
    assert missing.service_id=='storage' and missing.base_url is None
    configured=match_edge_route(path,_urls(storage_service_url='https://storage.owner/'))
    assert configured.base_url=='https://storage.owner'


@pytest.mark.parametrize('path',['/api/v1/storage/replays-export','/api/v1/storage/records-export','/api/v1/storage','/api/v1/storage/configure','/api/v1/storage/objects-export','/api/v1/storage/tenant-export'])
def test_storage_routing_does_not_restore_monolith_or_prefix_siblings(path):
    assert match_edge_route(path,_urls(storage_service_url='https://storage.owner')) is None
