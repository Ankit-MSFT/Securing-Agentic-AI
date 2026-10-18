"""ASR harness for the Step 1 (Identity / 2B) control.

Runs the same 2B attack as `attacks.baseline`, but against the hardened agent,
signed in as a Teller through Microsoft Entra. This is a local-only experiment:
the environment is pinned to SQLite and the local MCP server before anything
else is imported, so a stray cloud setting in `.env` cannot redirect the run.
"""

import os

os.environ["DB_BACKEND"] = "sqlite"
os.environ["MCP_SERVER_URL"] = os.getenv("ASR_MCP_URL", "http://localhost:8000/mcp")
