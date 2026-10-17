@echo off
REM Start the local MCP server (Step 1 authorization, SQLite backend)
REM
REM Usage: start-step2-mcp.bat

setlocal enabledelayedexpansion

echo.
echo Starting local MCP server (Step 1 authorization, SQLite backend)...
echo.

set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
REM Local SQLite while the Azure SQL adapter is parked (see Step 3)
set DB_BACKEND=sqlite

echo Starting MCP server on http://localhost:8000/mcp...
echo.

.\.venv\Scripts\python.exe -m agents.hardened.steps.step_01_authorization.server

endlocal
