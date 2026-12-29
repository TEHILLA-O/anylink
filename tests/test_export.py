"""OpenAI / Anthropic / MCP export formats."""

from __future__ import annotations

from pathlib import Path

from anylink.export import export_tools, openai_function_name
from tests.conftest import write_config

FIXTURE = Path(__file__).parent / "fixtures" / "petstore.json"


def test_export_formats(tmp_path: Path) -> None:
    config = write_config(
        tmp_path / "anylink.yaml",
        {"pets": {"type": "openapi", "spec": str(FIXTURE), "policy": "read-only"}},
    )
    mcp = export_tools(config, "mcp-json")
    openai = export_tools(config, "openai-tools")
    anthropic = export_tools(config, "anthropic-tools")

    names = {tool["name"] for tool in mcp["tools"]}
    assert "pets.listPets" in names
    assert all("inputSchema" in tool for tool in mcp["tools"])

    assert openai[0]["type"] == "function"
    assert "parameters" in openai[0]["function"]
    assert "." not in openai[0]["function"]["name"]

    assert "input_schema" in anthropic[0]
    assert anthropic[0]["name"] == openai_function_name("pets.createPet") or anthropic[0][
        "name"
    ].startswith("pets_")
