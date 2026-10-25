@echo off
REM Start the Streamlit UI of a hardened step against the local MCP server
REM
REM Prerequisites:
REM   - Local MCP server of the SAME step is running on localhost:8000 (start-local-mcp.bat [step])
REM   - Signed in with Entra (via Streamlit OAuth)
REM
REM Usage: start-local-ui.bat [step]     (default step_01_authorization)

setlocal enabledelayedexpansion

set STEP=%1
if "%STEP%"=="" set STEP=step_01_authorization

echo.
echo Starting Streamlit UI (%STEP%)...
echo.
echo Configuration:
echo   MCP Endpoint: http://localhost:8000/mcp
echo   Streamlit Port: 8501
echo   Database Backend: sqlite (forced)
echo.
echo Open browser to: http://localhost:8501 (Edge, Profile 5)
echo.

set PYTHONPATH=src
set PYTHONIOENCODING=utf-8
REM Core experiments are local: ignore the cloud MCP URL and backend kept in .env.
set DB_BACKEND=sqlite
set MCP_SERVER_URL=http://localhost:8000/mcp
set ENTRA_REDIRECT_URI=http://localhost:8501
set EDGE="C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
set EDGE_PROFILE=Profile 5

REM Open Edge with the chosen profile after Streamlit has had time to start.
start "" /b cmd /c "timeout /t 6 /nobreak >nul & start "" %EDGE% --profile-directory="%EDGE_PROFILE%" http://localhost:8501"

REM headless: stop Streamlit opening the default browser itself
.\.venv\Scripts\streamlit.exe run src\agents\hardened\steps\%STEP%\app.py --server.fileWatcherType none --server.headless true

endlocal
