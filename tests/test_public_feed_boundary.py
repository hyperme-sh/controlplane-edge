"""Retired public feed paths must stay outside the gateway's route tables."""
import pytest

from controlplane_edge.edge_routes import match_edge_route
from controlplane_edge.public_paths import is_public_path
from controlplane_edge.s3rch import browser_scope


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/api/ingest"),
    ("GET", "/api/feed/media"),
    ("GET", "/api/feed/conversation"),
    ("GET", "/api/live"),
])
def test_feed_operations_have_no_proxy_or_browser_scope(method, path):
    for candidate in (path, path + "/"):
        assert not is_public_path(candidate, method)
        assert browser_scope(method, candidate) is None
        assert match_edge_route(candidate) is None
