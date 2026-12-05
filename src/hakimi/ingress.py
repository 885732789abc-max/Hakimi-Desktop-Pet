"""Local & user-configured MCP endpoint helpers (zero hardcoded IPs or secrets)."""
from __future__ import annotations

DEFAULT_MCP_PORT = 17645
MCP_PATH = "/hakimi-mcp"


def local_mcp_endpoint(port: int = DEFAULT_MCP_PORT) -> str:
    return f"http://127.0.0.1:{int(port)}{MCP_PATH}"


def effective_mcp_endpoint(config) -> str:
    public_url = str(config["mcp_public_url"] or "").strip()
    if public_url:
        return public_url
    return local_mcp_endpoint(int(config["mcp_port"] or DEFAULT_MCP_PORT))
