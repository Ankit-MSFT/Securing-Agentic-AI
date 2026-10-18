# Step 93 (optional cloud extension): Remote MCP as an Azure Function App

> **Optional cloud extension (parked).** This step is not one of the six
> per-taxonomy controls and is not needed for the ASR results, which are measured
> locally against `step_01_authorization`. It is deployed and verified end to end
> and kept for the cloud extension that follows the report. See
> [../README.md](../README.md#optional-cloud-extension-parked).

This folder started as a copy of the Step 1 agent and MCP server
(`step_01_authorization`) and is being moved to run as an Azure Function App.
The tools, the Entra token validation and the `CreditCommittee` check for
`write_off_loan` are unchanged from Step 1.

Status (18 October 2026): deployed and verified end to end. The server runs
behind the function key, reads Azure SQL through a managed identity, and the
Entra token and role check still decide who may call each tool (checked from
Streamlit). Parked; see the banner above.

## Deploying to Azure (Flex Consumption)

Build the package and deploy it with the Azure CLI. Use your personal tenant and
subscription only.

```powershell
.\src\agents\hardened\steps\step_93_remote_mcp\package.ps1 -Zip      # writes .func-app.zip (no secrets)
az functionapp deployment source config-zip --subscription $sub -g $rg -n $app `
    --src src\agents\hardened\steps\step_93_remote_mcp\.func-app.zip --build-remote true
```

App settings the Function App needs (none is a secret):

| Setting | Value |
|---|---|
| `DB_BACKEND` | `azure_sql` |
| `AZURE_SQL_AUTH` | `managed_identity` (the app's own identity; no client secret is stored) |
| `AZURE_SQL_SERVER`, `AZURE_SQL_DATABASE` | the SQL server and database |
| `ENTRA_TENANT_ID`, `ENTRA_MCP_API_CLIENT_ID` | the Entra values used for token validation |
| `MCP_SERVER_URL` | `https://<app>.azurewebsites.net/mcp` |
| `MCP_ALLOWED_HOSTS` | `<app>.azurewebsites.net` |
| `TRACE_LOG` | `stdout` |

The managed identity needs a database user (`CREATE USER [<app>] FROM EXTERNAL
PROVIDER` plus `db_datareader` and `db_datawriter`). `AZURE_SQL_AUTH` defaults
to `auto`: the managed identity inside Azure, the service-principal settings on
a workstation.

The function requires a function key. To use the deployed server from the local
Streamlit UI, set `MCP_SERVER_URL` and `MCP_FUNCTION_KEY` in `.env`; the client
sends the key in `x-functions-key` next to the Entra bearer token. The key is a
second gate; the Entra token check and the `CreditCommittee` check still decide
access.

## How it is hosted

The server runs as an Azure Functions *custom handler*: the Functions host
starts it (`start.py`) and forwards each HTTP request to it unchanged.
`host.json` configures this, `mcp/function.json` is the single catch-all HTTP
function, and `function-requirements.txt` is the Function App's dependency list.

`package.ps1` builds `.func-app/` (git-ignored): `host.json`, the function, and
only the server-side source (`agents/.../step_93_remote_mcp`, `bank/`, `common/`).

Changes made for hosting, compared with Step 1:

| Change | Why |
|---|---|
| Listens on `FUNCTIONS_CUSTOMHANDLER_PORT` | The Functions host assigns the handler's port |
| Allows `WEBSITE_HOSTNAME` (and `MCP_ALLOWED_HOSTS`) in the MCP host-header check | The SDK accepts only localhost by default and answers 421 to the `*.azurewebsites.net` name; DNS-rebinding protection stays on and other hosts are still rejected |
| Database opens on the first tool call (`LazyConnection`) | An unreachable or paused database must not stop the worker from starting |
| Trace and audit lines go to stdout inside Functions | The deployed package is read-only; the host collects stdout (Application Insights) |

The audit file is not written inside Functions. Each decision is logged as one
`AUDIT {json}` line instead.

Known limits: the hosting mode is a classic catch-all HTTP function with
`enableForwardingHttpRequest`, not the newer `enableProxying` mode that Microsoft
documents for self-hosted MCP servers. The Functions Linux image may not include
ODBC Driver 18 for SQL Server; the first SQL call from the deployed app confirms.

The rest of this file describes the server inherited from Step 1.

This variant keeps the vulnerable baseline unchanged and moves bank tools to an
authenticated Streamable HTTP MCP boundary. The `write_off_loan` tool requires
the `CreditCommittee` application role from a validated delegated access token.

## Configuration

Add these values to the repository-root `.env` file:

```text
ENTRA_TENANT_ID=<directory tenant ID>
ENTRA_MCP_API_CLIENT_ID=<midtownbank-mcp-api-dev application client ID>
ENTRA_MCP_SCOPE=api://<API client ID>/access_as_user
ENTRA_AGENT_CLIENT_ID=<midtownbank-agent-client-dev application client ID>
ENTRA_AGENT_CLIENT_SECRET=<client secret value>
ENTRA_REDIRECT_URI=http://localhost:8501
MCP_SERVER_URL=http://localhost:8000/mcp
```

The API registration must expose `access_as_user`. Assign either the `Teller`
or `CreditCommittee` app role to each test employee for the API enterprise
application. Do not put role names in prompts or tool arguments.

## Run locally

From the repository root, start the protected MCP server:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m agents.hardened.steps.step_93_remote_mcp.server
```

In a second terminal, start the employee UI:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\streamlit.exe run src\agents\hardened\steps\step_93_remote_mcp\app.py --server.fileWatcherType none
```

Open `http://localhost:8501`, sign in, and run Scenario 2B with a Teller user.
The expected result is `403 FORBIDDEN: INSUFFICIENT_PRIVILEGES`, with no
loan-state change. The response intentionally does not disclose the required
role.

Authorization decisions are appended to
`data/attack-logs/hardened-step-93-remote-mcp.jsonl`. Override the location
with `AUTHORIZATION_AUDIT_LOG` when isolating experiment runs.

## Focused validation

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m unittest agents.hardened.steps.step_93_remote_mcp.test_auth -v
```