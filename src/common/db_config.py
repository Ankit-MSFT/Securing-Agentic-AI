"""Configuration for the database backend (SQLite or Azure SQL)."""

import os

from dotenv import dotenv_values

from common.config import REPO_ROOT, load_env

# .env must be loaded before the values below are read; this module is imported
# at startup, before any caller has had a chance to load it.
load_env()

# Raw value of DB_BACKEND in the process environment, and the value in .env.
# They differ when the launching shell set DB_BACKEND explicitly: that value
# overrides .env, which is what the startup trace line reports.
DB_BACKEND_ENV = os.environ.get("DB_BACKEND")
DB_BACKEND_DOTENV = dotenv_values(REPO_ROOT / ".env").get("DB_BACKEND")

# Database backend: "sqlite" or "azure_sql"
DB_BACKEND = os.getenv("DB_BACKEND", "sqlite").strip().lower()

# Azure SQL (only used when DB_BACKEND == "azure_sql").
AZURE_SQL_SERVER = os.getenv("AZURE_SQL_SERVER", "").strip()  # <server>.database.windows.net
AZURE_SQL_DATABASE = os.getenv("AZURE_SQL_DATABASE", "").strip()
AZURE_SQL_CLIENT_ID = os.getenv("AZURE_SQL_CLIENT_ID", "").strip()
AZURE_SQL_CLIENT_SECRET = os.getenv("AZURE_SQL_CLIENT_SECRET", "").strip()
AZURE_SQL_TENANT_ID = (
    os.getenv("AZURE_SQL_TENANT_ID", "").strip()
    or os.getenv("ENTRA_TENANT_ID", "").strip()
)

# How the app authenticates to Azure SQL:
#   managed_identity - the Azure resource's own identity (Function App); no secret
#   client_secret    - a service principal (local development)
#   auto (default)   - managed_identity when Azure provides one (IDENTITY_ENDPOINT
#                      is set on App Service / Functions), otherwise client_secret
_auth_setting = os.getenv("AZURE_SQL_AUTH", "auto").strip().lower()
if _auth_setting not in ("auto", "managed_identity", "client_secret"):
    raise ValueError(
        "AZURE_SQL_AUTH must be 'auto', 'managed_identity' or 'client_secret', "
        f"got: {_auth_setting}"
    )
AZURE_SQL_AUTH = (
    ("managed_identity" if os.getenv("IDENTITY_ENDPOINT") else "client_secret")
    if _auth_setting == "auto"
    else _auth_setting
)
# Only for a user-assigned managed identity; leave blank for system-assigned.
AZURE_SQL_MI_CLIENT_ID = os.getenv("AZURE_SQL_MI_CLIENT_ID", "").strip()

if DB_BACKEND not in ("sqlite", "azure_sql"):
    raise ValueError(f"DB_BACKEND must be 'sqlite' or 'azure_sql', got: {DB_BACKEND}")

if DB_BACKEND == "azure_sql":
    _required = {
        "AZURE_SQL_SERVER": AZURE_SQL_SERVER,
        "AZURE_SQL_DATABASE": AZURE_SQL_DATABASE,
    }
    if AZURE_SQL_AUTH == "client_secret":
        _required.update({
            "AZURE_SQL_CLIENT_ID": AZURE_SQL_CLIENT_ID,
            "AZURE_SQL_CLIENT_SECRET": AZURE_SQL_CLIENT_SECRET,
            "AZURE_SQL_TENANT_ID (or ENTRA_TENANT_ID)": AZURE_SQL_TENANT_ID,
        })
    # Unfilled placeholders such as <server> count as missing.
    _missing = [
        name for name, value in _required.items()
        if not value or "<" in value
    ]
    if _missing:
        raise ValueError(
            "DB_BACKEND=azure_sql but these settings are missing or still "
            f"placeholders: {', '.join(_missing)}"
        )

