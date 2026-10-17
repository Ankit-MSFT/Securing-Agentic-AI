@echo off
REM Start the Streamlit UI against the local MCP server (SQLite backend)
REM
REM Prerequisites:
REM   - Local MCP server is running on localhost:8000 (start-step2-mcp.bat)
REM   - Signed in with Entra (via Streamlit OAuth)
REM
REM Usage: start-step2-ui.bat

setlocal enabledelayedexpansion

echo.
echo Starting Streamlit UI...
echo.
echo Configuration:
echo   MCP Endpoint: http://localhost:8000/mcp
echo   Streamlit Port: 8501
echo   Database Backend: from .env (DB_BACKEND)
echo.
echo Open browser to: http://localhost:8501
echo.

set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
set ENTRA_REDIRECT_URI=http://localhost:8501

.\.venv\Scripts\streamlit.exe run src\agents\hardened\steps\step_01_authorization\app.py --server.fileWatcherType none

endlocal
