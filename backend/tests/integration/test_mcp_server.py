"""The MCP server over an in-memory transport: tool listing, list_companies, ask_filings (cited answer)."""

import pytest
from mcp import Client

from backend.agent.runner import AgentRunner
from backend.mcp_server.server import build_server, format_answer

pytestmark = pytest.mark.integration


@pytest.fixture
def server(settings):
    return build_server(settings, runner_factory=lambda s: AgentRunner.from_settings(s, corpora=("fixture",)))


def text_of(result) -> str:
    return "\n".join(block.text for block in result.content if getattr(block, "type", "") == "text")


async def test_tools_are_listed_with_read_only_hints(server):
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == {"ask_filings", "list_companies"}
    assert tools["ask_filings"].annotations.read_only_hint is True
    assert set(tools["ask_filings"].input_schema["properties"]) == {"question", "company", "fiscal_year"}


async def test_list_companies_and_ask(server):
    async with Client(server) as client:
        listing = text_of(await client.call_tool("list_companies", {}))
        answer = text_of(await client.call_tool("ask_filings", {"question": "What was ACME's FY25 revenue?"}))
        filtered = text_of(await client.call_tool("ask_filings", {"question": "What was the revenue?",
                                                                   "company": "globex", "fiscal_year": 2025}))  # fmt: skip
        advice = text_of(await client.call_tool("ask_filings", {"question": "Should I buy ACME?"}))
    assert "| ACME | ACME Ltd |" in listing and "FY25" in listing
    assert "12,450" in answer and "Sources:" in answer and "p.4" in answer and "numbers verified" in answer
    assert "8,940" in filtered
    assert "investment advice" in advice and "Sources:" not in advice


def test_format_answer_without_citations():
    text = format_answer({"answer": "I don't know.", "citations": [], "verification": {}, "disclaimer": "D"})
    assert text == "I don't know.\n\n_D_"
