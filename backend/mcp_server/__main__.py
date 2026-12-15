"""`python -m backend.mcp_server`: run the FilingLens MCP server over stdio."""

import logging
import sys

from backend.mcp_server.server import build_server


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)  # stdout is the MCP channel
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
