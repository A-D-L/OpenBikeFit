"""Entry point an AI agent client launches: ``python -m openbikefit.mcp`` (MCP over stdio)."""

from openbikefit.bootstrap import mcp_main

if __name__ == "__main__":
    mcp_main()
