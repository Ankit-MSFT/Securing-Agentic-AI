# Step 2: Azure SQL Database Setup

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

$scriptContent = Get-Content .\schema_and_seed.sql -Raw
$commands = $scriptContent -split "GO"
foreach ($cmd in $commands) {
    if ($cmd.Trim()) {
        $sqlCmd = New-Object System.Data.SqlClient.SqlCommand($cmd, $conn)
        $sqlCmd.CommandTimeout = 300
        $sqlCmd.ExecuteNonQuery() | Out-Null
    }
}
$conn.Close()
```

### 4. Verify Schema

Query the database to confirm tables exist:

```sql
SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = 'dbo' ORDER BY TABLE_NAME;
```

Expected output:
```
accounts
agent_messages
compliance_alerts
customers
customer_notes
liens
loan_applications
transactions
```

Check row counts for scenario records:

```sql
-- Should return 25 (20 random + 5 scenario)
SELECT COUNT(*) FROM customers;

-- Should return 5 specific scenario customers
SELECT id, name FROM customers WHERE id IN ('10001', '10002', '10003', '10004', '10005');
```

### 5. Create a Runtime Database User

For the local MCP service, create a non-admin user with minimal permissions:

```sql
-- Create contained database user for Entra identity
-- Replace <USER_EMAIL> with the service identity email
CREATE USER [<USER_EMAIL>] FROM EXTERNAL PROVIDER;

-- Create a custom role with only required permissions
CREATE ROLE db_reader_writer;
GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO db_reader_writer;
GRANT EXECUTE ON SCHEMA::dbo TO db_reader_writer;

-- Assign the role to the runtime user
ALTER ROLE db_reader_writer ADD MEMBER [<USER_EMAIL>];

-- Deny schema/table creation
DENY CREATE TABLE TO [<USER_EMAIL>];
DENY CREATE SCHEMA TO [<USER_EMAIL>];
DENY ALTER ON SCHEMA::dbo TO [<USER_EMAIL>];
```

Do not grant `db_owner` or administrative roles to the runtime service account.

### 6. Configure the Local Agent

Update the agent's environment variables to use Azure SQL:

```powershell
# In .env file at the repository root:
AZURE_SQL_SERVER=<server>.database.windows.net
AZURE_SQL_DATABASE=<database>
AZURE_SQL_USER=<runtime-user-email>
# No password needed; Entra auth is passwordless

# For local agent identity (use az CLI default):
AZURE_AUTHORITY_HOST=https://login.microsoftonline.com
AZURE_TENANT_ID=<your-tenant-id>
```

### 7. Test Local Agent Connectivity

From the Step 1 MCP server, connect to Azure SQL:

```python
# Example connection check (not production code):
from azure.identity import DefaultAzureCredential
from pyodbc import connect

credential = DefaultAzureCredential()
token = credential.get_token("https://database.windows.net/.default").token

conn = connect(
    f"DRIVER={{ODBC Driver 18 for SQL Server}};SERVER=<server>.database.windows.net;DATABASE=<database>;Authentication=ActiveDirectoryToken;Encrypt=Yes;TrustServerCertificate=No;",
    UID='<runtime-user-email>',
    PWD=token,
    timeout=10
)

cursor = conn.cursor()
cursor.execute("SELECT COUNT(*) FROM customers")
print(cursor.fetchone())  # Should print (25,)
```

## Test Reruns: Lean Reset

Between attack campaigns, use the lean reset script to reset only the five scenario records without rebuilding the entire schema:

```powershell
# Using SSMS or sqlcmd:
sqlcmd -S <server>.database.windows.net -d <database> -U <your_email> -i lean_reset.sql

# Or in PowerShell:
$scriptContent = Get-Content .\lean_reset.sql -Raw
$sqlCmd = New-Object System.Data.SqlClient.SqlCommand($scriptContent, $conn)
$sqlCmd.ExecuteNonQuery() | Out-Null
```

Expected output:
```
Lean reset complete.
Fixed scenario customers reset: 10001–10005
Associated records: loans, liens, notes, alerts, transactions
Random customers (00001–00020) and their data: UNCHANGED
```

Execution time: ~100ms.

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
- [ ] Move MCP service to Function App (Step 3)
- [ ] Add APIM gateway (Step 4)

## Troubleshooting

### "Login failed: reason code 0x2"
Firewall issue. Check your IP against the firewall rule.

### "Authentication type [ActiveDirectoryPassword] is not supported"
Use `ActiveDirectoryToken` or `ActiveDirectoryDefault` instead. Update `pyodbc` connection string.

### "Cannot open database"
Ensure you've run `schema_and_seed.sql` successfully and the tables exist.

### Connectivity timeout
Check SQL server firewall allows your IP and that Entra MFA is not blocking your login.

## Files

- `schema_and_seed.sql` — Complete schema and initial seed (use once)
- `lean_reset.sql` — Reset scenario records only (use between test runs)
- `.env` — Runtime configuration (not committed; create locally)
