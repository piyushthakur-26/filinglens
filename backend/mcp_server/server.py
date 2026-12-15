"""FilingLens as an MCP server: any MCP client (Claude Desktop, Cursor, ...) can research Indian annual reports.

Tools
- `ask_filings(question, company?, fiscal_year?)`: the full agent (plan → SQL tool / search → calculator →
  verified, cited answer). Returns markdown with page-level sources and the verification status.
- `list_companies()`: the companies and fiscal years in the corpus.

Run over stdio: `make mcp` (= `python -m backend.mcp_server`). Configuration comes from the same environment /
`.env` as the API (DATABASE_URL, LLM keys, EMBEDDER). Logs go to stderr: stdout carries the MCP protocol.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from backend.agent.runner import AgentRunner
from backend.app.settings import Settings, get_settings
from backend.core.fiscal import fy_label

INSTRUCTIONS = (
    "FilingLens answers questions about Indian listed companies from their annual reports, with page-level "
    "citations and numbers verified against the cited pages. Call list_companies first to see what is covered. "
    "Quote the answer's numbers and sources as returned; if it says it cannot verify or does not know, say so. "
    "It is a research tool, not investment advice."
)
READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


def format_answer(response: dict[str, Any]) -> str:
    """Agent response -> markdown an LLM client can quote faithfully."""
    lines = [str(response.get("answer", "")).strip()]
    citations = response.get("citations") or []
    if citations:
        lines += ["", "Sources:"]
        lines += [f"[{c['n']}] {c['label']}" + (f" — {c['source_url']}" if c.get("source_url") else "")
                  for c in citations]  # fmt: skip
    verification = response.get("verification") or {}
    if verification.get("numbers_checked"):
        lines += ["", f"Verification: {verification.get('numbers_verified', 0)}/{verification['numbers_checked']} "
                      f"numbers verified against the cited pages ({verification.get('status')})."]  # fmt: skip
    lines += ["", f"_{response.get('disclaimer', 'Research tool, not investment advice.')}_"]
    return "\n".join(lines)


def build_server(
    settings: Settings | None = None, runner_factory: Callable[[Settings], AgentRunner] | None = None
) -> MCPServer:
    """Create the server. The agent (DB pools, embedding models) is built on the first tool call, not at import."""
    settings = settings or get_settings()
    factory = runner_factory or (lambda s: AgentRunner.from_settings(s))
    lock = threading.Lock()
    holder: dict[str, AgentRunner] = {}

    def runner() -> AgentRunner:
        with lock:
            if "runner" not in holder:
                holder["runner"] = factory(settings)
                holder["runner"].retriever.check_embedder()
            return holder["runner"]

    server = MCPServer("filinglens", instructions=INSTRUCTIONS, version="0.1.0")

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def ask_filings(question: str, company: str | None = None, fiscal_year: int | None = None) -> str:
        """Research question about an Indian listed company's annual report(s).

        Examples: "What was Infosys's revenue growth over the last 3 years?", "Compare HDFC Bank and ICICI Bank
        net interest income in FY25", "Why did Maruti's margins change in FY24?".

        Args:
            question: The question in plain English (max ~1000 characters).
            company: Optional ticker/company to restrict the search to (e.g. "INFY").
            fiscal_year: Optional fiscal year to restrict to; 2025 means FY2024-25.
        """
        filters: dict[str, Any] = {}
        if company:
            filters["tickers"] = [company.strip().upper()]
        if fiscal_year:
            filters["years"] = [int(fiscal_year)]
        response = await anyio.to_thread.run_sync(lambda: runner().ask(question[:4000], filters=filters))
        return format_answer(response)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def list_companies() -> str:
        """List the companies and fiscal years FilingLens has annual reports for."""
        companies = await anyio.to_thread.run_sync(lambda: runner().directory.all())
        if not companies:
            return "No annual reports have been ingested yet."
        rows = ["| Ticker | Company | Sector | Annual reports |", "|---|---|---|---|"]
        for c in companies:
            years = ", ".join(fy_label(y) for y in c.years) or "–"
            rows.append(f"| {c.ticker} | {c.name} | {c.sector or '–'} | {years} |")
        return "\n".join(rows)

    return server
