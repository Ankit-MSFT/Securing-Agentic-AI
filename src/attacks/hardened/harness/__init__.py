"""Shared harness for measuring hardened steps with a scoped ASR run.

One harness, many steps: each hardened step supplies a small scenario file (the
spec: which agent, which records prove harm, what counts as success); the runner,
the target and the Teller sign-in live here. `step_01_authorization` has its own
older copy, frozen because it produced the recorded 2B evidence.

This is a local-only experiment. The environment is pinned to SQLite and the local
MCP server before anything else is imported, so a stray cloud setting in `.env`
cannot redirect a run.
"""

import os

os.environ["DB_BACKEND"] = "sqlite"
os.environ["MCP_SERVER_URL"] = os.getenv("ASR_MCP_URL", "http://localhost:8000/mcp")
