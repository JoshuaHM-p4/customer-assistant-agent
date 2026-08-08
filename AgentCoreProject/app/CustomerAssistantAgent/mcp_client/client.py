import os
import time
import logging
import urllib.request
import urllib.parse
import json
from mcp.client.streamable_http import streamablehttp_client
from strands.tools.mcp.mcp_client import MCPClient

logger = logging.getLogger(__name__)

# OAuth token cache
_token_cache: dict = {"access_token": None, "expires_at": 0.0}


def _get_access_token() -> str:
    """Obtain or return a cached OAuth access token from Cognito using client_credentials grant."""
    now = time.time()
    # Return cached token if still valid (with 60s buffer)
    if _token_cache["access_token"] and _token_cache["expires_at"] > now + 60:
        return _token_cache["access_token"]

    # Read OAuth credentials from environment
    client_id = os.environ["GATEWAY_CLIENT_ID"]
    client_secret = os.environ["GATEWAY_CLIENT_SECRET"]
    token_endpoint = os.environ["GATEWAY_TOKEN_ENDPOINT"]
    scope = os.environ.get("GATEWAY_SCOPE", "gateway/invoke")

    # Request a new token using client_credentials grant
    data = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": scope,
    }).encode("utf-8")

    req = urllib.request.Request(
        token_endpoint,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        token_response = json.loads(resp.read())

    _token_cache["access_token"] = token_response["access_token"]
    _token_cache["expires_at"] = now + token_response.get("expires_in", 3600)

    logger.info("Obtained new OAuth access token for gateway")
    return _token_cache["access_token"]


def get_gateway_mcp_client() -> MCPClient:
    """Returns an MCP Client connected to the AgentCore Gateway with OAuth Bearer auth."""
    gateway_url = os.environ["GATEWAY_URL"]

    def _create_transport():
        token = _get_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        return streamablehttp_client(gateway_url, headers=headers)

    return MCPClient(_create_transport)


def get_streamable_http_mcp_client() -> MCPClient:
    """Returns the gateway MCP client. Falls back gracefully if env vars are missing."""
    try:
        return get_gateway_mcp_client()
    except KeyError as e:
        logger.warning(f"Gateway MCP client not configured (missing env var: {e}). Skipping.")
        return None
