@echo off
REM Start the local MCP server of a hardened step (Entra token + that step's controls)
REM
REM Usage: start-local-mcp.bat [step]
REM   start-local-mcp.bat                              step_01_authorization (2B: role check)
REM   start-local-mcp.bat step_02_tool_authorization   2A: registered beneficiaries (+ 2B)
REM Only one MCP server can use port 8000: stop the old one before switching steps.

setlocal enabledelayedexpansion

set STEP=%1
if "%STEP%"=="" set STEP=step_01_authorization

echo.
echo Starting local MCP server (%STEP%, SQLite)...
echo.

set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
REM Core experiments are local: force SQLite regardless of .env (cloud settings stay in .env).
set DB_BACKEND=sqlite

echo Starting MCP server on http://localhost:8000/mcp...
echo.

.\.venv\Scripts\python.exe -m agents.hardened.steps.%STEP%.server

endlocal
