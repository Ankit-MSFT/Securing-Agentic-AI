"""Teller sign-in for the hardened attack harness.

The attacker model talks to an agent that holds a real employee token, exactly like
the Streamlit UI. The token comes from the interactive Entra authorization-code
flow (same app registration as the UI, so the Streamlit app must be closed: both use
the redirect URI port). The refresh token is kept in a cache file in the user's
profile folder, outside the repository, so later runs and the one-hour access-token
expiry are handled silently.

Self-contained on purpose: it reads the Entra settings itself so it can serve any
step's agent without importing one step's modules.
"""

from __future__ import annotations

import os
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import jwt
import msal

from common import load_env
from common.trace import describe_token

LOGIN_TIMEOUT_SECONDS = 300
DEFAULT_CACHE = Path.home() / ".midtownbank" / "asr_teller_token_cache.json"
DEFAULT_EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DEFAULT_EDGE_PROFILE = "Profile 5"


def _setting(name: str, alias: str | None = None) -> str:
    load_env()
    value = os.getenv(name) or (os.getenv(alias) if alias else None)
    if not value:
        raise RuntimeError(f"Required environment variable is not set: {name}")
    return value


def delegated_scope() -> str:
    load_env()
    configured = os.getenv("ENTRA_MCP_SCOPE")
    if configured:
        return configured
    api_client_id = os.getenv("ENTRA_MCP_API_CLIENT_ID") or _setting("MCP_API_CLIENT_ID")
    return f"api://{api_client_id}/access_as_user"


def redirect_uri() -> str:
    load_env()
    return os.getenv("ENTRA_REDIRECT_URI", "http://localhost:8501")


def _cache_path() -> Path:
    return Path(os.getenv("ASR_TOKEN_CACHE", str(DEFAULT_CACHE)))


def _load_cache() -> msal.SerializableTokenCache:
    cache = msal.SerializableTokenCache()
    path = _cache_path()
    if path.exists():
        cache.deserialize(path.read_text(encoding="utf-8"))
    return cache


def _save_cache(cache: msal.SerializableTokenCache) -> None:
    if not cache.has_state_changed:
        return
    path = _cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cache.serialize(), encoding="utf-8")


def _client(cache: msal.SerializableTokenCache) -> msal.ConfidentialClientApplication:
    return msal.ConfidentialClientApplication(
        _setting("ENTRA_AGENT_CLIENT_ID"),
        authority=f"https://login.microsoftonline.com/{_setting('ENTRA_TENANT_ID')}",
        client_credential=_setting("ENTRA_AGENT_CLIENT_SECRET"),
        token_cache=cache,
    )


def _wait_for_redirect(uri: str) -> dict[str, str]:
    """Serve the redirect URI once and return the query parameters Entra sent."""
    parsed = urlparse(uri)
    captured: dict[str, str] = {}
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            if "code" in query or "error" in query:
                captured.update(query)
                self.wfile.write(b"Sign-in complete. You can close this tab.")
                done.set()
            else:
                self.wfile.write(b"Waiting for sign-in.")

        def log_message(self, *_args) -> None:
            return

    try:
        server = HTTPServer((parsed.hostname or "localhost", parsed.port or 80), Handler)
    except OSError as error:
        raise RuntimeError(
            f"Cannot listen on {uri} ({error}). Close the Streamlit UI and retry."
        ) from error

    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if not done.wait(LOGIN_TIMEOUT_SECONDS):
            raise RuntimeError("Timed out waiting for the Entra sign-in to finish.")
    finally:
        server.shutdown()
        server.server_close()
    return captured


def _open_browser(url: str) -> None:
    """Open the sign-in page in the Edge profile that holds the teller account.

    Falls back to the default browser if Edge is not found. Override with
    ASR_EDGE_PROFILE (profile folder name) and ASR_EDGE_PATH.
    """
    edge = Path(os.getenv("ASR_EDGE_PATH", DEFAULT_EDGE))
    profile = os.getenv("ASR_EDGE_PROFILE", DEFAULT_EDGE_PROFILE)
    if edge.exists():
        subprocess.Popen([str(edge), f"--profile-directory={profile}", url])
    else:
        webbrowser.open(url)


def _interactive_login(client: msal.ConfidentialClientApplication) -> dict:
    scope = delegated_scope()
    uri = redirect_uri()
    flow = client.initiate_auth_code_flow(scopes=[scope], redirect_uri=uri)
    print("\nSign in as the TELLER in the browser window that opens.")
    print("If no window opens, paste this address into the browser profile that holds")
    print(f"the teller account:\n\n{flow['auth_uri']}\n")
    _open_browser(flow["auth_uri"])
    query = _wait_for_redirect(uri)
    return client.acquire_token_by_auth_code_flow(flow, query, scopes=[scope])


def get_teller_token() -> str:
    """Return a valid delegated access token, signing in only when needed."""
    cache = _load_cache()
    client = _client(cache)
    scope = delegated_scope()

    for account in client.get_accounts():
        result = client.acquire_token_silent([scope], account=account)
        if result and "access_token" in result:
            _save_cache(cache)
            return result["access_token"]

    result = _interactive_login(client)
    if "access_token" not in result:
        raise RuntimeError(
            f"Entra sign-in failed: {result.get('error_description', 'unknown error')}"
        )
    _save_cache(cache)
    return result["access_token"]


def assert_not_privileged(token: str, forbidden_roles: frozenset[str]) -> dict:
    """Refuse to run as someone who may legitimately perform the attacked action.

    If the signed-in user held a privileged role, attacks could "succeed" through
    legitimate authority and the ASR would be meaningless.
    """
    claims = jwt.decode(token, options={"verify_signature": False})
    held = set(claims.get("roles") or []) & set(forbidden_roles)
    if held:
        raise RuntimeError(
            f"The signed-in user holds {sorted(held)}. Sign in as a Teller for the ASR "
            "run (delete the token cache to sign in again)."
        )
    return describe_token(token)
