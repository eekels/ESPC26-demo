"""Load the hand-written OpenAPI specs and derive evaluator tool definitions.

The official OpenAPI tool sample loads the spec with `jsonref.loads` so that `$ref`s are
inlined before the spec is sent to Foundry. `resolve_refs` does the same for local refs
without an extra dependency (and is unit tested in tests/test_openapi_specs.py).
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from .config import AGENTS_DIR

SPEC_FILES = {
    "v1": AGENTS_DIR / "openapi" / "travel_api_v1.json",
    "v2": AGENTS_DIR / "openapi" / "travel_api_v2.json",
}
OPERATION_ID_PATTERN = re.compile(r"^[A-Za-z_-]+$")  # letters, '-' and '_' only (OpenAPI tool rule)
HTTP_METHODS = ("get", "post", "put", "patch", "delete")


def load_raw(version: str = "v1") -> dict[str, Any]:
    with open(SPEC_FILES[version], encoding="utf-8") as handle:
        return json.load(handle)


def _lookup(root: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        raise ValueError(f"Only local $refs are supported: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node


def resolve_refs(node: Any, root: dict[str, Any] | None = None, _stack: tuple[str, ...] = ()) -> Any:
    """Return a copy of node with every local $ref replaced by its target."""
    root = node if root is None else root
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str):
            ref = node["$ref"]
            if ref in _stack:
                raise ValueError(f"Circular $ref: {ref}")
            return resolve_refs(copy.deepcopy(_lookup(root, ref)), root, _stack + (ref,))
        return {key: resolve_refs(value, root, _stack) for key, value in node.items()}
    if isinstance(node, list):
        return [resolve_refs(value, root, _stack) for value in node]
    return node


def load_spec(version: str = "v1", base_url: str | None = None) -> dict[str, Any]:
    """Spec ready for OpenApiFunctionDefinition: refs inlined and the real server URL injected."""
    raw = load_raw(version)
    spec = resolve_refs(raw)
    spec.pop("components", None)  # everything is inlined now
    if base_url:
        spec["servers"] = [{"url": base_url.rstrip("/")}]
    return spec


def operations(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    result = []
    for path, item in spec.get("paths", {}).items():
        for method in HTTP_METHODS:
            if method in item:
                result.append((path, method, item[method]))
    return result


def tool_definitions(version: str = "v1") -> list[dict[str, Any]]:
    """Function-style tool definitions (name, description, parameters) for tool-aware evaluators."""
    spec = load_spec(version)
    definitions = []
    for _path, _method, op in operations(spec):
        properties: dict[str, Any] = {}
        required: list[str] = []
        for param in op.get("parameters", []):
            schema = dict(param.get("schema", {}))
            if param.get("description"):
                schema["description"] = param["description"]
            properties[param["name"]] = schema
            if param.get("required"):
                required.append(param["name"])
        body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        if body:
            properties.update(body.get("properties", {}))
            required.extend(body.get("required", []))
        definitions.append({
            "name": op["operationId"],
            "description": f"{op.get('summary', '')}. {op.get('description', '')}".strip(),
            "parameters": {"type": "object", "properties": properties, "required": required},
        })
    return definitions
