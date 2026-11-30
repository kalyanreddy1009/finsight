"""Entry point for `uv run python -m app.mcp` (stdio transport)."""

from app.mcp.server import main

raise SystemExit(main())
