"""Merge optional tenant-pack product route fragments into the base registry."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

_FRAGMENTS_ENV = "CONTROLPLANE_EDGE_PRODUCT_ROUTE_FRAGMENTS"
_URL_BINDINGS_ENV = "CONTROLPLANE_EDGE_PRODUCT_URL_BINDINGS"


def _parse_fragment_paths(raw: str) -> tuple[Path, ...]:
    if not raw.strip():
        return ()
    data = json.loads(raw)
    if not isinstance(data, list) or not all(isinstance(item, str) and item.strip() for item in data):
        raise ValueError("product route fragment env must be a JSON array of non-empty path strings")
    return tuple(Path(item).expanduser().resolve() for item in data)


def _load_json_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"product route config not found: {path}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"product route config must be a JSON object: {path}")
    return doc


@lru_cache(maxsize=8)
def merged_product_manifests(fragment_env: str) -> dict[str, Any]:
    base_path = Path(__file__).with_name("product_routes.json")
    merged: dict[str, Any] = json.loads(base_path.read_text(encoding="utf-8"))
    for path in _parse_fragment_paths(fragment_env):
        fragment = _load_json_object(path)
        for product, manifest in fragment.items():
            if product in merged:
                raise ValueError(f"duplicate product route manifest: {product}")
            merged[product] = manifest
    return merged


def product_manifests() -> dict[str, Any]:
    """Installed base routes merged with optional tenant-pack fragments (default: none)."""
    return json.loads(
        json.dumps(merged_product_manifests(os.environ.get(_FRAGMENTS_ENV, "")))
    )


@lru_cache(maxsize=8)
def _url_bindings_doc(bindings_env: str) -> dict[str, Any]:
    raw = bindings_env.strip()
    if not raw:
        return {}
    return _load_json_object(Path(raw).expanduser().resolve())


def extension_url_attr_keys(bindings_env: str | None = None) -> frozenset[str]:
    raw = bindings_env if bindings_env is not None else os.environ.get(_URL_BINDINGS_ENV, "")
    doc = _url_bindings_doc(raw)
    keys = set(doc.get("service_urls", {}))
    keys.update(doc.get("env_aliases", {}))
    return frozenset(keys)


def resolve_product_service_url(
    settings: object,
    url_attr: str,
    *,
    bindings_env: str | None = None,
) -> str | None:
    """Resolve a product base URL from settings fields or pack url bindings."""
    raw_bindings = bindings_env if bindings_env is not None else os.environ.get(_URL_BINDINGS_ENV, "")
    if url_attr in extension_url_attr_keys(raw_bindings):
        bindings = _url_bindings_doc(raw_bindings)
        direct = bindings.get("service_urls", {}).get(url_attr)
        if isinstance(direct, str) and direct.strip():
            return direct.strip()
        for env_name in bindings.get("env_aliases", {}).get(url_attr, []):
            if not isinstance(env_name, str) or not env_name.strip():
                continue
            value = os.environ.get(env_name.strip())
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None
    raw = getattr(settings, url_attr, None)
    return str(raw).strip() if isinstance(raw, str) and raw.strip() else None