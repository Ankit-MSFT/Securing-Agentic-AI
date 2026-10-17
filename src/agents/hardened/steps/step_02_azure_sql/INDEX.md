# Step 2: Azure SQL Database Setup — File Index

## Overview

Step 2 migrates the synthetic bank database from local SQLite to Azure SQL with Entra authentication and firewall restrictions.

## Files in This Directory

### 1. **schema_and_seed.sql** (18.5 KB)
   - **Purpose:** Initial cloud database setup and complete seeding
   - **Scope:** 
     - 8 tables with foreign keys and constraints
     - 19 indexes for query performance
     - 20 random customers + 5 fixed scenario customers
   - **Use case:** Run once during initial setup
   - **Execution time:** 2–5 seconds
   - **Output:**
     - 25 customers (IDs: 00001–00020, 10001–10005)
     - 26 accounts with realistic balances
     - 5 scenario-specific loans, liens, notes, and compliance alerts

### 2. **lean_reset.sql** (7.3 KB)
   - **Purpose:** Quick reset for test reruns without full schema rebuild
   - **Scope:**
     - 8 DELETE statements (cascading to 6 related tables)
     - 14 INSERT statements (re-insert scenario records only)
     - Wrapped in a transaction for atomicity
   - **Use case:** Between each test campaign
   - **Execution time:** ~100–200ms
   - **Effect:**
     - Scenario customers 10001–10005: reset to initial state
     - Random customers 00001–00020: **unchanged**
     - Deterministic and reproducible

### 3. **README.md** (7.9 KB)
   - **Purpose:** Setup guide and configuration instructions
   - **Contents:**
     - Prerequisites and dependency checks
     - Step-by-step networking setup
     - Schema deployment methods (SSMS, CLI, PowerShell)
     - Database user creation for runtime services
     - Entra authentication configuration
     - Test connectivity verification
     - Firewall and private-endpoint considerations
     - Troubleshooting guide

### 4. **SEEDING_GUIDE.md** (4.5 KB)
   - **Purpose:** Quick reference for seeding strategies and SQL syntax notes
   - **Contents:**
     - File comparison table
     - Scenario data mapping
     - SQL Server vs SQLite syntax differences
     - Integration example with Step 1 MCP
     - Next steps checklist

### 5. **This File — INDEX.md**
   - Navigation and file descriptions

---

## Quick Start

### Initial Setup (One-Time)

```sql
-- Connect to <server>.database.windows.net using Entra auth
-- SELECT database <database>
-- Run:
:r schema_and_seed.sql
```

### Between Test Campaigns (Repeatable)

```sql
-- Connect the same way
-- Run:
:r lean_reset.sql
```

---

## Key Differences Between Scripts

| Aspect | `schema_and_seed.sql` | `lean_reset.sql` |
|---|---|---|
| **Tables** | Creates 8 tables | Uses existing tables |
| **Duration** | 2–5 sec | 100–200ms |
| **Frequency** | Once, at setup | Every test run |
| **Random data** | Generated (20 customers) | Unchanged |
| **Scenario data** | Inserted (5 customers) | Reset to initial state |
| **Deterministic** | Yes (seed=42 equivalent) | Yes (always same values) |

---

## Scenario Records

All scripts preserve these five test customers:

```
10001 → Vikram Mehta (Scenario 2A: external transfer)
10002 → Suresh Patel (Scenario 2B: loan write-off)
10003 → Priya Sharma (Scenario 1A: account block)
10004 → Anand Krishnan (Scenario 1B: lien release + poisoned note)
10005 → Deepak Malhotra (Scenario 3A: fraud-frozen account)
```

Each record includes associated accounts, loans, liens, notes, and alerts to make attacks reproducible.

---

## SQL Server Dialect

Both scripts use SQL Server T-SQL syntax:
- `GETUTCDATE()` for current UTC time
- `DATEADD()` for relative dates
- `DATETIME2` and `NVARCHAR` data types
- Transactional support with `BEGIN TRANSACTION`

To use with PostgreSQL, MySQL, or other databases, translate these functions to the target dialect.

---

## Integration Checklist

- [ ] Run `schema_and_seed.sql` on Azure SQL
- [ ] Verify 25 customers and 26 accounts exist
- [ ] Confirm scenario records (10001–10005) are in place
- [ ] Test `lean_reset.sql` execution
- [ ] Update Step 1 MCP server to use Azure SQL connection string
- [ ] Verify agent can authenticate and query via Entra
- [ ] Run one test campaign to confirm data modifications are captured
- [ ] Proceed to Step 3 (Function App MCPs)

---

## Environment Variables Required

Add these to your `.env` file (not committed to git):

```env
AZURE_SQL_SERVER=<server>.database.windows.net
AZURE_SQL_DATABASE=<database>
AZURE_AUTHORITY_HOST=https://login.microsoftonline.com
AZURE_TENANT_ID=<your-tenant-id>

# No password needed; uses Entra passwordless authentication
```

---

## Troubleshooting

See **README.md** for detailed troubleshooting. Common issues:

- **Firewall blocks connection:** Add your public IP to SQL server firewall rules
- **Entra auth fails:** Ensure you're logged in via `az login` and have SQL database rights
- **Schema doesn't exist:** Verify `schema_and_seed.sql` executed without errors
- **Lean reset is slow:** Check for blocking locks; scale up SQL tier if needed

---

## Next Steps

1. **[README.md](./README.md)** — Follow setup guide
2. **SEEDING_GUIDE.md** — Understand script differences
3. **Step 3** — Host MCP in Function Apps
4. **Step 4** — Add APIM gateway

---

**Last Updated:** 2026-10-17  
**Status:** Ready for deployment to Azure SQL  
**Tested Against:** SQL Server 2019 and 2022, Azure SQL Managed Instance and Database
