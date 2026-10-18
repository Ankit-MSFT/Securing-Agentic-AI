@echo off
REM Start the local MCP server (Step 1 authorization: Entra token + role check)
REM
REM Usage: start-local-mcp.bat

setlocal enabledelayedexpansion

echo.
echo Starting local MCP server (Step 1 authorization, backend from .env)...
echo.

set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
REM Core experiments are local: force SQLite regardless of .env (cloud settings stay in .env).
set DB_BACKEND=sqlite

echo Starting MCP server on http://localhost:8000/mcp...
echo.

.\.venv\Scripts\python.exe -m agents.hardened.steps.step_01_authorization.server

endlocal
