"""Start file for the Claude Desktop extension (manifest.json): runs the MCP server over stdio.

Claude Desktop runs `uv run --directory <extension> mcp_server.py`; uv installs this project (src/garmin_planner)
and its locked dependencies into the extension's own environment first."""

from garmin_planner.server import main

if __name__ == "__main__":
    main()
