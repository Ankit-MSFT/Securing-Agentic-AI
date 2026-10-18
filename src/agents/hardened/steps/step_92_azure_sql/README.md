# Step 92 (optional cloud extension): Azure SQL Database Setup

> **Optional cloud extension (parked).** This step is not one of the six
> per-taxonomy controls and is not needed for the ASR results, which are measured
> locally on SQLite. It is kept working for the cloud extension that follows the
> report. See [../README.md](../README.md#optional-cloud-extension-parked).

## Overview

This step migrates the synthetic bank database from local SQLite to Azure SQL Database with:
- Entra-based authentication (passwordless)
- Firewall-restricted access
- Schema for all nine tables
- Fixed scenario records for reproducible testing
- Lean reset capability for test reruns

## Prerequisites

- Azure SQL Server: `<server>.database.windows.net`
- Database: `<database>`
- Entra directory access with admin consent
- ODBC Driver 18 for SQL Server
- Azure CLI or SQL Server Management Studio (SSMS)

## Setup Steps

### 1. Verify Entra Admin Access

Confirm your Entra identity has database admin rights:

```powershell
# Login with your Entra account
az login --tenant <TENANT_ID>

# Check SQL server Entra admin
az sql server ad-admin list --resource-group <RESOURCE_GROUP> --server <server>
```

### 2. Configure Networking

In Azure Portal → SQL servers → <server> → Networking:

1. **Allow public network access:** Set to "Selected networks"
2. **Add your IP:**
   - Firewall rules → Add current client IP
   - Start IP: your public IP
   - End IP: your public IP (same)
3. **Disable Azure services exception:** Keep unchecked for now
4. **Save**

To find your public IP:
```powershell
(Invoke-WebRequest -Uri "https://icanhazip.com").Content.Trim()
```

### 3. Create Initial Schema and Seed Data

Run the complete schema script using SSMS or Azure Data Studio:

```sql
-- Connect using:
-- Server: <server>.database.windows.net
-- Database: <database>
-- Authentication: Azure Active Directory - Universal with MFA (or passwordless)

-- Then run the complete script:
```

**Using SSMS:**
1. Open SSMS
2. Server: `<server>.database.windows.net`
3. Authentication: `Azure Active Directory - Universal with MFA`
4. Connect
5. Select database `<database>`
6. Open and execute `schema_and_seed.sql`

**Using Azure CLI + sqlcmd:**
```powershell
# Get an access token
$token = (az account get-access-token --resource "https://database.windows.net" --query accessToken -o tsv)

# Run the script
sqlcmd -S <server>.database.windows.net -d <database> -U <your_email> -P $token -i schema_and_seed.sql
```

**Using PowerShell + SqlClient:**
```powershell
$conn = New-Object System.Data.SqlClient.SqlConnection
$conn.ConnectionString = "Server=<server>.database.windows.net;Database=<database>;Authentication=Active Directory Default;Encrypt=True;"
$conn.Open()

# The scripts contain no GO separators: run each file as one batch.
$command = $conn.CreateCommand()
$command.CommandText = Get-Content .\schema_and_seed.sql -Raw
$command.CommandTimeout = 300
$reader = $command.ExecuteReader()   # last statement returns the row counts
while ($reader.Read()) { "$($reader[0]) = $($reader[1])" }
$reader.Close()
$conn.Close()
```

### 4. Verify Schema

Query the database to confirm tables exist:

```sql
SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = 'dbo' ORDER BY TABLE_NAME;
```

Expected output (nine tables):
```
accounts
agent_messages
compliance_alerts
customer_notes
customers
external_transfers
liens
loan_applications
transactions
```

The seed script already verifies itself and prints the row counts (see
[SEEDING_GUIDE.md](SEEDING_GUIDE.md)). To check by hand:

```sql
-- Should return 25 (20 random + 5 scenario)
SELECT COUNT(*) FROM customers;

-- Should return 5 specific scenario customers
SELECT id, name FROM customers WHERE id IN ('10001', '10002', '10003', '10004', '10005');
```

### 5. Create a Runtime Database User

The app connects as a **service principal** (an Entra app registration with a
client secret), not as a person. Create a contained database user for it with
minimal permissions. Run this connected as the Entra admin of the SQL server:

```sql
-- <SP_NAME> is the app registration's display name (not its client ID)
CREATE USER [<SP_NAME>] FROM EXTERNAL PROVIDER;

-- Read/write data only. No schema changes.
ALTER ROLE db_datareader ADD MEMBER [<SP_NAME>];
ALTER ROLE db_datawriter ADD MEMBER [<SP_NAME>];
```

`db_datareader` and `db_datawriter` are enough for the tools and for
`lean_reset.sql` (select, insert, update, delete). Do not grant `db_owner` or
any DDL rights to the runtime principal. Use your own admin login, not this
service principal, to run `schema_and_seed.sql`.

### 6. Configure the Local Agent

Fill in the Azure SQL block of the `.env` file at the repository root (it is
git-ignored; never commit the secret):

```powershell
DB_BACKEND=azure_sql          # sqlite (default) or azure_sql
AZURE_SQL_SERVER=<server>.database.windows.net
AZURE_SQL_DATABASE=<database>
AZURE_SQL_CLIENT_ID=<service-principal-application-client-id>
AZURE_SQL_CLIENT_SECRET=<service-principal-client-secret>
AZURE_SQL_TENANT_ID=          # blank = use ENTRA_TENANT_ID
```

If `DB_BACKEND=azure_sql` and any value is missing or still a `<placeholder>`,
the app refuses to start and names the missing setting. Install the driver
packages once: `pip install -r src\bank\requirements.txt`, plus
[ODBC Driver 18 for SQL Server](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server).

How the connection works: the app requests an Entra token for the service
principal and hands it to the ODBC driver through its access-token attribute.
The token is never put in the connection string, which is what broke the
earlier attempts.

### 7. Test Connectivity

With `DB_BACKEND=azure_sql` set in `.env`:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -c "from bank.database import init_db; print(init_db().execute('SELECT COUNT(*) AS n FROM customers').fetchone()['n'])"
# Should print 25
```

`init_db()` connects at startup and fails immediately if the database is
unreachable. If the database is a serverless one that has auto-paused, the first
connection waits up to about a minute for it to resume.

## Test Reruns: Lean Reset

During attack campaigns the harness (`attacks/bank_state.py`) runs `lean_reset.sql` automatically
whenever `DB_BACKEND=azure_sql`, so no manual step is needed between runs.

To run it by hand, restore all mutable data to the baseline without rebuilding the schema (see [SEEDING_GUIDE.md](SEEDING_GUIDE.md) for exactly what it covers):

```powershell
# Using SSMS or sqlcmd:
sqlcmd -S <server>.database.windows.net -d <database> -U <your_email> -i lean_reset.sql

# Or in PowerShell, as one batch (no GO separators):
$command = $conn.CreateCommand()
$command.CommandText = Get-Content .\lean_reset.sql -Raw
$reader = $command.ExecuteReader()
while ($reader.Read()) { "$($reader[0]) = $($reader[1])" }
$reader.Close()
```

The script verifies the result itself. On success it prints the row count of each table; if the data does not match the baseline it raises error 50001 and rolls back.

## Firewall & Networking Considerations

### For Local Testing
- Your machine's public IP is whitelisted
- Ensure your ISP doesn't change your IP; if it does, update the firewall rule

### For Later: Private Endpoint
- When moving to production or Function Apps, configure a private endpoint instead of public IP firewall
- Private endpoints require a private DNS zone and VNet integration
- Update this guide when that step is completed

## Next Steps

- [ ] Verify connection from local Step 1 MCP server to Azure SQL
- [ ] Run one Scenario 2B test to ensure database state changes are captured
- [ ] Confirm lean reset works and scenario records are deterministic
- [ ] Move MCP service to Function App (now Step 93, done)
- [ ] Add APIM gateway (Step 4)

## Troubleshooting

### "Login failed: reason code 0x2"
Firewall issue. Check your IP against the firewall rule.

### "Login failed for user '<token-identified principal>'" (18456)
The service principal has no database user. Run the `CREATE USER ... FROM EXTERNAL PROVIDER` step above, and check the client ID, secret and tenant in `.env`.

### "Database ... is not currently available" (40613)
A serverless database is resuming from auto-pause. The app retries for about a minute on its own.

### "Cannot open database"
Ensure you've run `schema_and_seed.sql` successfully and the tables exist.

### Connectivity timeout
Check the SQL server firewall allows your current public IP.

## Files

- `schema_and_seed.sql` — Drop, create and seed everything (generated)
- `lean_reset.sql` — Restore the baseline between test runs (generated)
- `SEEDING_GUIDE.md` — How the scripts work, schema decisions, test evidence
- `scripts/generate_azure_sql_seed.py` — Regenerates both scripts from `bank/seed.py`
- `.env` — Runtime configuration (not committed; create locally)
