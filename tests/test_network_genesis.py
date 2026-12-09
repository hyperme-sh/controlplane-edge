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
    return ".".join(b64(n.to_bytes(private.curve.key_size // 8, "big")) for n in (xy.x, xy.y))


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
    founder = ec.generate_private_key(ec.SECP384R1())
    issuer = public(founder)
    policy = dict(v=1, kind=BREAK_GLASS, parameter=issuer, fallback=FREEZE)

    def signed_row(root):
        parts = ["sociacl-network-chain-v1", "network-genesis", "hyperme.sh", "ES384", root,
                 "1", BREAK_GLASS, issuer, FREEZE]
        data = b"".join(len(part).to_bytes(4, "little") + part.encode() for part in parts)
        r, s = utils.decode_dss_signature(founder.sign(data, ec.ECDSA(hashes.SHA384())))
        sig = b64(r.to_bytes(48, "big") + min(s, ORDER - s).to_bytes(48, "big"))
        return dict(v=1, kind="network-genesis", principal="hyperme.sh", alg="ES384",
                    rootKey=root, policy=policy, sig=sig)

    row = signed_row(public(ec.generate_private_key(ec.SECP384R1())))
    p256_root = signed_row(public(ec.generate_private_key(ec.SECP256R1())))
    anchor = respx.get(ACL + BASE + "/founder").mock(return_value=httpx.Response(200, json={
        "principal": "hyperme.sh", "founderKey": issuer}))
    store = respx.put(ACL + BASE + "/genesis").mock(return_value=httpx.Response(201))
    with TestClient(app) as client:
        assert client.put(BASE + "/genesis", json={"record": row}).status_code == 201
        assert client.put(BASE + "/genesis", json={"record": {**row, "sig": ""}}).status_code == 403
        assert client.put(BASE + "/genesis", json={"record": p256_root}).status_code == 403
        assert client.put(BASE + "/genesis", json={"record": {**row, "rootKey": "malformed"}}).status_code == 403
        for alg in ("ES256", "unknown"):
            assert client.put(BASE + "/genesis", json={"record": {**row, "alg": alg}}).status_code == 403
        unsigned_algorithm = dict(row)
        unsigned_algorithm.pop("alg")
        assert client.put(BASE + "/genesis", json={"record": unsigned_algorithm}).status_code == 403
        wrong_curve = public(ec.generate_private_key(ec.SECP256R1()))
        anchor.mock(return_value=httpx.Response(200, json={"principal": "hyperme.sh", "founderKey": wrong_curve}))
        assert client.put(BASE + "/genesis", json={"record": row}).status_code == 403
        assert client.post(BASE + "/records", json={"record": {}}).status_code == 401
    assert anchor.call_count == 8
    assert store.call_count == 1
