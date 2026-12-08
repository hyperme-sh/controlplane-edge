import base64

import httpx
import pytest
import respx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from fastapi import FastAPI
from fastapi.testclient import TestClient

from controlplane_edge.network_genesis import BREAK_GLASS, FREEZE, ORDER
from controlplane_edge.public_paths import is_public_path
from controlplane_edge.register_cross_cutting import register_gateway_cross_cutting

BASE = "/api/v1/acl/networks/hyperme.sh"
ACL = "http://acl.edge.test"


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def public(private):
    xy = private.public_key().public_numbers()
    return ".".join(b64(n.to_bytes(32, "big")) for n in (xy.x, xy.y))


@pytest.mark.parametrize("network", ["hyperme.sh", "s3r.ch"])
def test_exact_public_routes(network):
    base = f"/api/v1/acl/networks/{network}"
    assert is_public_path(base + "/genesis", "PUT")
    assert is_public_path(base + "/recovery", "GET")
    for path, method in [(base + "/records", "POST"), (base + "/recovery/", "GET"),
                         (base + "/founder", "GET"), (base + "/genesis", "POST"),
                         (base + "/recovery/more", "GET"), ("/api/v1/acl/networks/other/recovery", "GET")]:
        assert not is_public_path(path, method)


@respx.mock
def test_verification_precedes_enrollment(monkeypatch):
    monkeypatch.setenv("CPEDGE_ACL_SERVICE_URL", ACL)
    monkeypatch.setenv("CPEDGE_RATE_LIMIT_PER_MINUTE", "5000")
    app = FastAPI()
    register_gateway_cross_cutting(app)
    founder = ec.generate_private_key(ec.SECP256R1())
    issuer, root = public(founder), public(ec.generate_private_key(ec.SECP256R1()))
    policy = dict(v=1, kind=BREAK_GLASS, parameter=issuer, fallback=FREEZE)
    parts = ["sociacl-network-chain-v1", "network-genesis", "hyperme.sh", root,
             "1", BREAK_GLASS, issuer, FREEZE]
    data = b"".join(len(part).to_bytes(4, "little") + part.encode() for part in parts)
    r, s = utils.decode_dss_signature(founder.sign(data, ec.ECDSA(hashes.SHA256())))
    sig = b64(r.to_bytes(32, "big") + min(s, ORDER - s).to_bytes(32, "big"))
    row = dict(v=1, kind="network-genesis", principal="hyperme.sh", rootKey=root, policy=policy, sig=sig)
    anchor = respx.get(ACL + BASE + "/founder").mock(return_value=httpx.Response(200, json={
        "principal": "hyperme.sh", "founderKey": issuer}))
    store = respx.put(ACL + BASE + "/genesis").mock(return_value=httpx.Response(201))
    with TestClient(app) as client:
        assert client.put(BASE + "/genesis", json={"record": row}).status_code == 201
        assert client.put(BASE + "/genesis", json={"record": {**row, "sig": ""}}).status_code == 403
        assert client.post(BASE + "/records", json={"record": {}}).status_code == 401
    assert anchor.call_count == 2
    assert store.call_count == 1
