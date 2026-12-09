"""Public entry points for the two v0 networks and their founding signature."""
import base64
import json

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

NETWORKS = ("hyperme.sh", "s3r.ch")
PUBLIC = {
    (method, f"/api/v1/acl/networks/{network}/{action}"): network
    for network in NETWORKS for method, action in (("GET", "recovery"), ("PUT", "genesis"))
}
ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFC7634D81F4372DDF581A0DB248B0A77AECEC196ACCC52973
BREAK_GLASS = "founding-organization-break-glass"
FREEZE = "freeze-until-out-of-band-proof"


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON member")
    return obj


def compact(value, size):
    if not isinstance(value, str) or len(value) != (size * 8 + 5) // 6:
        raise ValueError("invalid length")
    raw = base64.urlsafe_b64decode(value + "==")
    if len(raw) != size or base64.urlsafe_b64encode(raw).rstrip(b"=").decode() != value:
        raise ValueError("invalid encoding")
    return raw


def public_key(value, *, founder=False):
    x, y = value.split(".")
    size, curve = (48, ec.SECP384R1()) if founder or len(x) == 64 else (32, ec.SECP256R1())
    return ec.EllipticCurvePublicNumbers(
        int.from_bytes(compact(x, size), "big"), int.from_bytes(compact(y, size), "big"), curve
    ).public_key()


def verify_genesis(body, network, founder):
    try:
        envelope = json.loads(body.decode("utf-8"), object_pairs_hook=unique)
        row = envelope["record"]
        if (set(envelope) != {"record"} or set(row) != {"v", "kind", "principal", "alg", "rootKey", "policy", "sig"}
                or isinstance(row["v"], bool) or row["v"] != 1 or row["kind"] != "network-genesis"
                or row["principal"] != network or row["alg"] != "ES384"):
            return False
        p = row["policy"]
        if (p != {"v": 1, "kind": BREAK_GLASS, "parameter": founder, "fallback": FREEZE}
                or isinstance(p["v"], bool) or row["rootKey"] == founder):
            return False
        public_key(row["rootKey"])
        signing = bytearray()
        for field in ("sociacl-network-chain-v1", row["kind"], network, row["alg"], row["rootKey"],
                      "1", BREAK_GLASS, founder, FREEZE):
            part = field.encode("utf-8")
            signing.extend(len(part).to_bytes(4, "little"))
            signing.extend(part)
        signature = compact(row["sig"], 96)
        r, s = int.from_bytes(signature[:48], "big"), int.from_bytes(signature[48:], "big")
        if not 0 < r < ORDER or not 0 < s <= ORDER // 2:
            return False
        public_key(founder, founder=True).verify(
            utils.encode_dss_signature(r, s), bytes(signing), ec.ECDSA(hashes.SHA384()))
        return True
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError, InvalidSignature):
        return False


async def enrollment_status(client, base, network, body):
    # Only the private ACL origin supplies the anchor. Do not relay the applicant's
    # record or any of its headers during the lookup.
    try:
        url = f"{base}/api/v1/acl/networks/{network}/founder"
        response = await client.send(httpx.Request("GET", url), follow_redirects=False)
        response.raise_for_status()
        anchor = response.json()
        if anchor["principal"] != network or not isinstance(anchor["founderKey"], str):
            return 503
        return 200 if verify_genesis(body, network, anchor["founderKey"]) else 403
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return 503
