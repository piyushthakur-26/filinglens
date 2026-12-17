# Using FilingLens from an MCP client

FilingLens ships an [MCP](https://modelcontextprotocol.io) server with two read-only tools:

| Tool | What it does |
|---|---|
| `list_companies()` | Companies and fiscal years in the corpus |
| `ask_filings(question, company?, fiscal_year?)` | Runs the full agent and returns a cited, verified answer (markdown with page-level sources) |

The server runs locally over stdio and reads the same configuration as the API: the repo's `.env`
(`DATABASE_URL`, `LLM_PROVIDER`, `GEMINI_API_KEY`, `EMBEDDER`...). With `LLM_PROVIDER=fake` it works with no keys
on the fixture reports. Keys stay in `.env`; none go into the client config below.

Prerequisites: `make setup`, a database with reports ingested (`make db && make ingest-fixtures`, or real reports),
and the absolute path of your clone (below: `/ABSOLUTE/PATH/TO/filinglens`).

## Client configuration
Most MCP clients read an `mcpServers` block. Add:
```json
{
  "mcpServers": {
    "filinglens": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/filinglens", "run", "python", "-m", "backend.mcp_server"]
    }
  }
}
```
- **Cursor:** `~/.cursor/mcp.json` (global) or `.cursor/mcp.json` (per project).
- **VS Code:** `.vscode/mcp.json` in the workspace (use `"servers"` as the top-level key).
- **Desktop assistants:** paste the block into the app's MCP / developer config and restart it.

Then ask, e.g. *"Using FilingLens, compare Infosys and Maruti Suzuki net profit margin for FY25."*
If `uv` is not found, use its absolute path (`which uv`).

## Check it works without a client
```bash
make mcp    # starts the server on stdio (Ctrl-C to stop); it prints nothing until a client connects
env -u VIRTUAL_ENV uv run pytest backend/tests/integration/test_mcp_server.py -q
```
