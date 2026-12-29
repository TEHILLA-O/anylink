"""OpenAPI 3.x tool generation and mocked invocation."""

from __future__ import annotations

from pathlib import Path

import httpx
import respx

from anylink.catalog import Catalog
from anylink.connectors.openapi import OpenApiRuntime, iter_operations, load_spec_document
from anylink.models import OpenApiConnector
from tests.conftest import write_config

FIXTURE = Path(__file__).parent / "fixtures" / "petstore.json"


def test_parse_openapi_operations() -> None:
    spec = load_spec_document(str(FIXTURE), timeout=5, allow_private_network=False)
    ops = {item["id"]: item for item in iter_operations(spec)}
    assert set(ops) == {"listPets", "createPet", "getPet"}
    assert ops["getPet"]["method"] == "GET"


def test_openapi_tools_and_invoke(public_dns: None) -> None:
    runtime = OpenApiRuntime(
        "pets",
        OpenApiConnector(spec=str(FIXTURE), policy="full"),
    )
    tools = {tool.name: tool for tool in runtime.list_tools()}
    assert "pets.listPets" in tools
    assert "pets.getPet" in tools
    assert "petId" in tools["pets.getPet"].input_schema["properties"]
    assert "name" in tools["pets.createPet"].input_schema["properties"]

    with respx.mock:
        respx.get("https://api.example.test/v1/pets").mock(
            return_value=httpx.Response(200, json=[{"name": "milo"}])
        )
        respx.get("https://api.example.test/v1/pets/42").mock(
            return_value=httpx.Response(200, json={"name": "milo"})
        )
        listed = runtime.call("listPets", {"limit": 2}, confirmed=False)
        fetched = runtime.call("getPet", {"petId": "42"}, confirmed=False)
    assert listed["status"] == 200
    assert listed["body"][0]["name"] == "milo"
    assert fetched["body"]["name"] == "milo"
    runtime.close()


def test_openapi_write_blocked_by_read_only_policy(public_dns: None) -> None:
    runtime = OpenApiRuntime(
        "pets",
        OpenApiConnector(spec=str(FIXTURE), policy="read-only"),
    )
    try:
        runtime.call("createPet", {"name": "nori"}, confirmed=True)
        raise AssertionError("expected policy error")
    except Exception as exc:
        assert "read-only" in str(exc)
    runtime.close()


def test_catalog_openapi_namespaced(tmp_path: Path, public_dns: None) -> None:
    config = write_config(
        tmp_path / "anylink.yaml",
        {"pets": {"type": "openapi", "spec": str(FIXTURE), "policy": "full"}},
    )
    catalog = Catalog(config)
    names = [tool.name for tool in catalog.list_tools()]
    assert "pets.listPets" in names
    catalog.close()
