@echo off
REM Start the local MCP server (Step 1 authorization, SQLite backend)
REM
REM Usage: start-step2-mcp.bat

setlocal enabledelayedexpansion

echo.
echo Starting local MCP server (Step 1 authorization, backend from .env)...
echo.

set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
REM Backend (sqlite or azure_sql) is read from .env (DB_BACKEND)

echo Starting MCP server on http://localhost:8000/mcp...
echo.

.\.venv\Scripts\python.exe -m agents.hardened.steps.step_01_authorization.server

endlocal
