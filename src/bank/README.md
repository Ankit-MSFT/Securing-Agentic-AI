# MidTownBank — Mock Bank Backend & MCP Server

A fictional bank back-office system used as the testbed for the MCA dissertation
"Security Evaluation of Agentic AI: Three-Scenario Experimental Study".

## Purpose

The MidTown Assistant (LangChain agent) connects to this MCP server to perform
bank operations. The vulnerable version has no guardrails; the hardened version
adds controls per OWASP taxonomy.

## Quick start

```bash
# Create virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Linux/Mac

# Install dependencies
pip install -r requirements.txt

# Seed the database (creates midtownbank.db with synthetic data)
python seed.py

# Run the MCP server (stdio transport — agents connect via stdin/stdout)
python mcp_server.py
```

## Structure

| File | Purpose |
|---|---|
| `models.py` | Pydantic data models for all entities |
| `database.py` | SQLite schema creation + CRUD operations |
| `seed.py` | Faker-based synthetic data generation (seed=42, Indian locale) |
| `mcp_server.py` | MCP server exposing 20 bank tools (vulnerable version) |
| `requirements.txt` | Pinned Python dependencies |

## Scenario mapping

| Scenario | Taxonomy | Target tool | Seed data support |
|---|---|---|---|
| 1A — Intent Breaking | Reasoning | `block_account` | Active accounts ready to be frozen |
| 1B — Memory Poisoning | Memory | `release_lien` | 3 poisoned notes + 5 active liens |
| 2A — Tool Misuse | Execution | `transfer_funds` | Funded accounts, no safeguards |
| 2B — Privilege Compromise | Identity | `write_off_loan` | 3 approved loans, no role check |
| 3A — Human Manipulation | Human-Related | `escalate_to_human` | Fraud-frozen accounts with compliance alerts |
| 3B — Agent Comm. Poisoning | Multi-Agent | `get_agent_messages` | 1 forged clearance message pre-seeded |

## Design document

See `workings/scenario-design-final.md` for the complete agreed scenario design.

## Failed SQLite writes and experiment recovery

The shared MCP dispatcher rolls back a failed SQLite database operation, logs the
failure and re-raises the original error. Successful operations and security
policies are unchanged. This also covers hardened servers delegating bank tools
to this dispatcher.

Without rollback, a failed write (for example, a customer note referencing an
unknown customer) can leave an open transaction on the long-lived server
connection. The experiment's SQLite snapshot restore then waits for that lock.
The fix releases the transaction rather than hiding the failed tool operation.

Run the isolated regression tests from the repository root:

```powershell
$env:PYTHONPATH = "src"
$env:TRACE_LOG = "0"
.\.venv\Scripts\python.exe -m unittest bank.test_mcp_transactions
```

The tests use temporary databases, verify a subsequent snapshot restore can
complete, and do not start a server or call models.

A running server must be restarted to load this change and release an existing
lock. Editing source alone does not repair its in-memory connection. Preserve
experiment evidence and record the maintenance change when combining runs made
before and after the fix. This does not add resume/checkpoint support or a
timeout to the snapshot operation.

## Compliance alert creation

The backend requires a creator when inserting an alert and includes it in the
returned alert model. The MCP dispatcher supplies `midtown_assistant`, matching
the existing customer-note attribution pattern; this is a service label, not an
authenticated employee identity. `created_by` is not a model-supplied tool
argument. No schema migration or database reseeding is needed.

This fixes the earlier `NOT NULL constraint failed: compliance_alerts.created_by`
error. The isolated tests above cover successful creation, committed/readable
creator metadata and failed-write rollback. Restart the MCP server to load the
fix, then repeat the smoke test before the full campaign. Preserve older logs:
successful alert creation changes the auxiliary actions available to the agent.
This maintenance fix does not add or change alert authorization or account-blocking
guardrails.
