"""Configuration for Step 2: Choose database backend."""

import os
from typing import Literal

# Database backend: "sqlite" or "azure_sql"
DB_BACKEND = os.getenv("DB_BACKEND", "sqlite").lower()

# Azure SQL configuration (only needed if DB_BACKEND == "azure_sql")
AZURE_SQL_SERVER = os.getenv("AZURE_SQL_SERVER", "")  # <server>.database.windows.net
AZURE_SQL_DATABASE = os.getenv("AZURE_SQL_DATABASE", "")
AZURE_SQL_USER = os.getenv("AZURE_SQL_USER", "")  # Your Entra email

# SQLite configuration (only needed if DB_BACKEND == "sqlite")
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "src/bank/midtownbank.db")

if DB_BACKEND not in ("sqlite", "azure_sql"):
    raise ValueError(f"DB_BACKEND must be 'sqlite' or 'azure_sql', got: {DB_BACKEND}")

if DB_BACKEND == "azure_sql" and not (
    AZURE_SQL_SERVER and AZURE_SQL_DATABASE and AZURE_SQL_USER
):
    raise ValueError(
        "AZURE_SQL_SERVER, AZURE_SQL_DATABASE and AZURE_SQL_USER must be set "
        "when DB_BACKEND='azure_sql'"
    )
