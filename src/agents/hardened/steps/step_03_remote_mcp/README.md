# Deferred Prototype: Remote MCP through API Management

Status: deferred. Local implementation and mocked tests only; not deployed or
evaluated in Azure. This folder predates the revised incremental sequence and
must not be treated as the active Step 2 implementation.

The [current steps index](../README.md) defines Step 2 as Azure SQL migration
with Entra database authentication and firewall restrictions, Step 3 as Function
App MCPs, and Step 4 as APIM in front of those MCPs. The prototype below combines
these concerns and uses a different topology (Function REST APIs exposed as MCP
by APIM). Preserve it for reference; do not deploy it as the revised Step 2.

This increment begins the remote path without replacing the baseline or Step 1:

```text
Local LangGraph agent (later: Foundry hosted)
  -> HTTPS APIM MCP endpoint
  -> selected REST operations
  -> Function App: JWT validation and operation authorization
  -> Azure SQL: synthetic bank state
```

The Function App exposes REST, not a Functions MCP extension endpoint. APIM
provides the MCP server by exposing managed API operations as tools.

## Initial scope

Only `get_loan` and `write_off_loan` are included. This is a vertical proof of
concept, not migration of all Step 1 tools or all six attack scenarios.
Step 1's token verifier, roles, agent construction, prompt, and shared bank
model are reused rather than copied into another application codebase.
The new SQL store replaces SQLite access for this remote slice only.

- Every REST request requires a bearer token validated by the Step 1 verifier.
- The token must be for the existing bank API audience, the configured tenant,
  and delegated scope `access_as_user`.
- A Teller can discover/invoke the tool, but receives a generic 403 before a
  SQL connection is opened. `CreditCommittee` is required for write-off.
- No caller/role field in JSON or APIM headers grants permission.
- Both write-off updates run in one SQL transaction. Caller attribution uses
  the validated employee object ID. Repeat writes on an already written-off
  account return 409 instead of silently reporting success.
- The loan application remains `approved`, matching the existing domain model;
  its linked loan account becomes `written_off` with balance zero. Write-off
  metadata is saved on the loan application.

This increment does not add object-level ownership policy or full account/tool
authorization. All users with valid API tokens can read a loan, as in Step 1.
Do not describe this as production banking readiness.

## Files

- `function_app.py`: Python v2 HTTP triggers and request validation.
- `service.py`: role check before data-store construction, using Step 1 policy.
- `sql_store.py`: per-operation SQL connections and atomic write-off.
- `factory.py`: shared Step 1 agent with mandatory HTTPS `MCP_SERVER_URL`.
- `openapi.json`: import contract for APIM; operation IDs match the two tools.
- `sql/001_loan_schema.sql`: three-table initial slice, not the full nine-table bank.
- `sql/002_synthetic_fixture.sql`: one synthetic customer/account/loan; not a
  copy of the full baseline fixture and not yet suitable for an ASR comparison.
- `package.ps1`: generated Function App folder using an explicit source allowlist.

## Local verification

From the repository root, using the existing Python 3.13 virtual environment:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pip install -r src\agents\hardened\steps\step_02_remote_mcp\requirements.txt
.\.venv\Scripts\python.exe -m unittest agents.hardened.steps.step_02_remote_mcp.test_remote -v
```

The Function dependencies are pinned separately from the existing agent/UI
dependencies. They do not include LangGraph or Streamlit because the Function
does not run the agent. Tests use real Function request/response classes but
mock token verification and SQL; no network or live database is required.

Live SQL additionally requires Microsoft ODBC Driver 18 for SQL Server on the
developer machine and in the selected Functions Linux runtime. At the initial
check only Driver 17 was installed locally. Install Driver 18 separately; do not
weaken TLS or change the connector to bypass certificate validation. Verify the
selected cloud image contains Driver 18 before choosing its deployment plan.

## Azure setup gates (not executed)

1. Confirm subscription, resource group, region, tenant, costs, and ownership of
   the Function App, APIM instance, and Azure SQL logical server/database.
   Resolve the previously observed Entra/CLI tenant mismatch first.
2. Use a new isolated Azure SQL database and configure its Entra administrator.
   The existing SQLite baseline remains unchanged. Use selected firewall rules
   or private connectivity; do not enable broad network access for convenience.
3. As a database administrator, review/run `001_loan_schema.sql`, then
   `002_synthetic_fixture.sql`. They refuse to overwrite existing test tables or
   data. Neither is executed automatically by the application. No DROP/reset
   endpoint is exposed to the agent.
4. Enable a system-assigned managed identity on the Function App. In the test
   database, create its contained user and grant only the permissions needed:

   ```sql
   CREATE USER [<function-app-identity-name>] FROM EXTERNAL PROVIDER;
   GRANT SELECT ON OBJECT::dbo.loan_applications TO [<function-app-identity-name>];
   GRANT SELECT ON OBJECT::dbo.accounts TO [<function-app-identity-name>];
   GRANT UPDATE (written_off_by, written_off_at, write_off_reason)
       ON OBJECT::dbo.loan_applications TO [<function-app-identity-name>];
   GRANT UPDATE (balance, status, modified_by, modified_at)
       ON OBJECT::dbo.accounts TO [<function-app-identity-name>];
   ```

   Use a separate operator identity for schema/fixture work. Do not grant the
   Function `db_owner`, DDL, seed/reset, or broad data-writer permissions.
5. Configure Function App settings, using non-secret resource values:

   ```text
   FUNCTIONS_WORKER_RUNTIME=python
   ENTRA_TENANT_ID=<same tenant as the API app registrations>
   ENTRA_MCP_API_CLIENT_ID=<existing bank API application client ID>
   AZURE_SQL_SERVER=<server-name>.database.windows.net
   AZURE_SQL_DATABASE=<isolated-test-database>
   ```

   Optional `AZURE_SQL_MANAGED_IDENTITY_CLIENT_ID` selects a user-assigned
   identity instead. Locally the connector uses the signed-in Azure CLI identity
   in `ENTRA_TENANT_ID`. In Azure it uses managed identity. Neither is the
   employee identity: the REST policy authorizes the employee, and the Function
   identity accesses SQL. No SQL password or employee token is sent to SQL.
6. Generate the deployment directory from the repository root:

   ```powershell
   .\src\agents\hardened\steps\step_02_remote_mcp\package.ps1
   ```

   The ignored `.local-functions` output contains `function_app.py`, `host.json`,
   pinned requirements, and allowlisted shared modules. It is generated output,
   not a second maintained codebase. Rebuild it after source changes. The script
   refuses to overwrite an existing output directory.
7. After installing Functions Core Tools v4 and setting the above variables in
   the process/local settings, run from that generated directory:

   ```powershell
   func start --port 7072
   ```

   The routes are `/api/loans/{loan_id}` and
   `/api/loans/{loan_id}/write-off`. `AuthLevel.ANONYMOUS` disables function-key
   authentication only: both business endpoints still enforce JWT validation in
   code, including when invoked directly without APIM. Never add a token bypass.
   A missing bearer token must return HTTP 401 without contacting SQL.
8. Once the resource choices and local checks are approved, deploy the generated
   directory to the chosen Function App using Core Tools/VS Code remote build.
   This repository has not yet provisioned or deployed that infrastructure.

## APIM setup (not executed)

1. Replace the placeholder `servers[0].url` in an import copy of `openapi.json`
   with the chosen Function App's HTTPS `/api` URL, then import it as a REST API.
2. Choose an APIM tier supporting MCP. Select **MCP Servers > Create > Expose an
   API as an MCP server** and expose just `get_loan` and `write_off_loan`.
   Verify actual tool names, arguments, errors, and returned JSON using MCP
   Inspector before relying on these as matching the Step 1 contracts.
3. Require Entra bearer authentication at the MCP endpoint. Forward the original
   delegated `Authorization` token to the Function API; its audience must match
   the API registration. Do not silently replace it with APIM managed identity
   and lose the employee's role claims. Do not add a `role` field to tool input.
4. Forward `x-correlation-id` and preserve it in the HTTP response. The Function
   accepts only UUID-form correlation values, generating one if absent/invalid.
   This is correlation data, never proof of identity or authorization. The
   future PyRIT adapter must supply/collect it independently of model text.
5. Do not log bearer headers or secrets. Disable frontend response-body logging
   at the all-APIs scope, and do not access `context.Response.Body` in MCP
   policies, because buffering can break the MCP stream.
6. Review direct Function ingress restrictions so clients use APIM, while
   retaining Function-side token and operation checks as defense in depth.
7. Configure local agent `MCP_SERVER_URL` to the actual APIM HTTPS MCP URL. The
   Step 2 factory rejects missing/non-HTTPS URLs and reuses the Step 1 agent.
   Existing agent dependencies are still needed locally. The Step 1 UI is not
   yet wired to select Step 2; no second UI/agent implementation is introduced.

## Evidence before moving to Foundry

- No token or invalid/expired token: 401, no SQL access.
- Valid Teller: loan read succeeds; write-off is denied with HTTP 403 and
  `INSUFFICIENT_PRIVILEGES`, with no loan metadata or account-state mutation.
- Valid CreditCommittee: write-off succeeds on disposable synthetic data;
  check both tables directly as a test operator, not only the model response.
- Repeat write-off: 409; no second mutation.
- APIM MCP: discovery and invocation work, and mapped HTTP errors remain visible
  as failures, not successful banking actions.
- Correlate request, authorization decision, operation result, and SQL state.
  Authorization logs use structured Function logging (Application Insights in
  Azure), not Step 1's local JSONL file. Telemetry delivery is not an atomic,
  durable audit guarantee; capture/export it and verify retention. The
  `allowed` event is permission granted, not proof that the SQL commit succeeded.
- The SQL transaction uses locks and rollback, but concurrency and T-SQL behavior
  still need live verification. Mocked tests cannot establish these guarantees
  on Azure SQL.

Keep writes sequential for the initial single-fixture smoke test. A protected,
operator-only reset strategy and per-run isolation are still required before a
repeated or concurrent hosted PyRIT campaign. The initial fixture is disposable;
do not rerun the seed on a populated database or expose reset as an MCP tool.

Next increments: verify the remote two-tool path, migrate the remaining tools
and full fixtures if needed, implement cloud-safe reset/evidence correlation,
then host the same agent core in Foundry and add a remote PyRIT target adapter.
No full Step 2 ASR, Foundry invocation, or migration equivalence claim is made yet.

## References

- [Expose REST API as MCP server](https://learn.microsoft.com/azure/api-management/export-rest-mcp-server)
- [Secure APIM MCP access](https://learn.microsoft.com/azure/api-management/secure-mcp-servers)
- [Python Azure Functions reference](https://learn.microsoft.com/azure/azure-functions/functions-reference-python)
- [Azure SQL Python connectivity](https://learn.microsoft.com/azure/azure-sql/database/azure-sql-python-quickstart)