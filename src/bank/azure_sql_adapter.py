"""Azure SQL connection that mimics the parts of sqlite3 the bank code uses.

bank/database.py was written against sqlite3 (``conn.execute(...)`` with ``?``
placeholders, ``sqlite3.Row`` rows, ``conn.commit()``). This adapter lets the
same code run on Azure SQL without changing any tool logic.

Authentication is a Microsoft Entra identity, chosen by ``auth``:

* ``client_secret`` - a service principal (local development).
* ``managed_identity`` - the managed identity of the Azure resource running the
  code (Function App); no secret exists anywhere.

Either way the token is passed to the ODBC driver through its access-token
attribute; it must not be placed in the connection string, which the driver
cannot parse.
"""

from __future__ import annotations

import re
import struct
import time
from typing import Any, Iterator, Optional

import pyodbc
from azure.identity import ClientSecretCredential, ManagedIdentityCredential

from common.trace import brief, get_trace

_trace = get_trace("sql")

SQL_COPT_SS_ACCESS_TOKEN = 1256  # msodbcsql.h
SQL_SCOPE = "https://database.windows.net/.default"

# SQLSTATEs meaning the connection itself is gone (not a bad query).
_CONNECTION_LOST = {"08001", "08003", "08S01", "08S02", "01002"}
# Azure SQL serverless can be auto-paused; the first login then fails while it resumes.
_RESUMING = ("40613", "not currently available", "40197", "40501")

_LIMIT = re.compile(r"\s+LIMIT\s+(\?|\d+)\s*;?\s*$", re.IGNORECASE)
_SELECT = re.compile(r"\bSELECT\b", re.IGNORECASE)
_READ_ONLY = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)


def to_tsql(query: str, params: tuple) -> tuple[str, tuple]:
    """Translate the one SQLite-only construct the bank code uses: LIMIT.

    ``SELECT ... LIMIT ?`` becomes ``SELECT TOP (?) ...``. The placeholder moves
    to the front of the statement, so its parameter moves to the front too.
    """
    match = _LIMIT.search(query)
    if not match:
        return query, params
    limit = match.group(1)
    query = query[: match.start()]
    if limit == "?":
        query = _SELECT.sub("SELECT TOP (?)", query, count=1)
        params = (params[-1], *params[:-1])
    else:
        query = _SELECT.sub(f"SELECT TOP ({limit})", query, count=1)
    return query, params


class AzureSQLRow:
    """Row supporting row["col"], row[0], keys() and dict(row), like sqlite3.Row."""

    __slots__ = ("_keys", "_values")

    def __init__(self, keys: list[str], values: tuple):
        self._keys = keys
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        try:
            return self._values[self._keys.index(key)]
        except ValueError:
            raise IndexError(f"No item with that key: {key}") from None

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def keys(self) -> list[str]:
        return list(self._keys)


class AzureSQLCursor:
    def __init__(self, cursor: pyodbc.Cursor):
        self._cursor = cursor
        self._keys = [c[0] for c in cursor.description] if cursor.description else []

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def fetchone(self) -> Optional[AzureSQLRow]:
        if not self._keys:
            return None
        row = self._cursor.fetchone()
        return AzureSQLRow(self._keys, row) if row is not None else None

    def fetchall(self) -> list[AzureSQLRow]:
        if not self._keys:
            return []
        return [AzureSQLRow(self._keys, row) for row in self._cursor.fetchall()]

    def close(self) -> None:
        self._cursor.close()


def build_credential(
    auth: str,
    tenant_id: str,
    client_id: str,
    client_secret: str,
    managed_identity_client_id: str = "",
):
    """The Entra credential used to request the SQL access token."""
    if auth == "managed_identity":
        # System-assigned identity unless a user-assigned client id is given.
        return ManagedIdentityCredential(client_id=managed_identity_client_id or None)
    if auth == "client_secret":
        return ClientSecretCredential(tenant_id, client_id, client_secret)
    raise ValueError(f"Unknown Azure SQL auth mode: {auth!r}")


class AzureSQLConnection:
    """Lazy, self-healing connection authenticated with an Entra identity."""

    def __init__(
        self,
        server: str,
        database: str,
        client_id: str = "",
        client_secret: str = "",
        tenant_id: str = "",
        auth: str = "client_secret",
        managed_identity_client_id: str = "",
    ):
        self.server = server
        self.database = database
        self.auth = auth
        self._credential = build_credential(
            auth, tenant_id, client_id, client_secret, managed_identity_client_id
        )
        self._conn: Optional[pyodbc.Connection] = None
        # True once this transaction has written; a lost connection is then not
        # safe to retry, because the earlier writes would be silently dropped.
        self._dirty = False

    # --- connection management -------------------------------------------

    def _connection_string(self) -> str:
        return (
            "DRIVER={ODBC Driver 18 for SQL Server};"
            f"SERVER=tcp:{self.server},1433;"
            f"DATABASE={self.database};"
            "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=60;"
        )

    def _connect_attrs(self) -> dict:
        token = self._credential.get_token(SQL_SCOPE).token.encode("utf-16-le")
        packed = struct.pack(f"<I{len(token)}s", len(token), token)
        return {SQL_COPT_SS_ACCESS_TOKEN: packed}

    def _open(self, autocommit: bool = False) -> pyodbc.Connection:
        attempts = 6
        started = time.perf_counter()
        for attempt in range(1, attempts + 1):
            try:
                connection = pyodbc.connect(
                    self._connection_string(),
                    attrs_before=self._connect_attrs(),
                    autocommit=autocommit,
                )
                _trace.info(
                    "connect ok db=%s attempts=%d ms=%d",
                    self.database,
                    attempt,
                    (time.perf_counter() - started) * 1000,
                )
                return connection
            except pyodbc.Error as error:
                resuming = any(marker in str(error) for marker in _RESUMING)
                if not resuming or attempt == attempts:
                    _trace.error("connect FAILED: %s", brief(error, 200))
                    raise
                _trace.warning("database resuming; retry %d/%d in 10s", attempt, attempts)
                time.sleep(10)
        raise AssertionError("unreachable")

    def _connect(self) -> pyodbc.Connection:
        if self._conn is None:
            self._conn = self._open()
            self._dirty = False
        return self._conn

    def _drop(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except pyodbc.Error:
                pass
            self._conn = None

    # --- sqlite3-style API -------------------------------------------------

    def execute(self, query: str, params: tuple = ()) -> AzureSQLCursor:
        query, params = to_tsql(query, tuple(params))
        started = time.perf_counter()
        for attempt in (1, 2):
            try:
                cursor = self._connect().cursor()
                cursor.execute(query, params)
                break
            except pyodbc.Error as error:
                if not (error.args and error.args[0] in _CONNECTION_LOST):
                    _trace.error("%s FAILED: %s", brief(query), brief(error, 160))
                    raise
                # The server rolled back any open transaction with the dead
                # connection. Always start clean; retry only if no write was lost.
                had_writes = self._dirty
                self._drop()
                _trace.warning(
                    "connection lost (%s); %s",
                    error.args[0],
                    "write in flight, not retrying" if had_writes else "reconnecting",
                )
                if had_writes or attempt == 2:
                    raise
        is_write = not _READ_ONLY.match(query)
        if is_write:
            self._dirty = True
        _trace.info(
            "%s %s ms=%d%s",
            "write" if is_write else "read",
            brief(query),
            (time.perf_counter() - started) * 1000,
            f" rows={cursor.rowcount}" if is_write else "",
        )
        return AzureSQLCursor(cursor)

    def commit(self) -> None:
        if self._conn is not None:
            self._conn.commit()
            if self._dirty:
                _trace.info("commit")
        self._dirty = False

    def rollback(self) -> None:
        if self._conn is not None:
            try:
                self._conn.rollback()
            except pyodbc.Error:
                # Connection already dead: the server has rolled back for us.
                self._drop()
            if self._dirty:
                _trace.warning("rollback")
        self._dirty = False

    def close(self) -> None:
        self._drop()

    def __enter__(self) -> "AzureSQLConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()

    # --- scripts -----------------------------------------------------------

    def run_script(self, script: str) -> list[tuple[str, int]]:
        """Run a whole T-SQL script as one batch on its own connection.

        Used for lean_reset.sql. Returns the rows of the last result set (the
        scripts end with per-table row counts). Errors raised by the script,
        including its own verification failure, propagate.
        """
        connection = self._open(autocommit=True)
        started = time.perf_counter()
        _trace.info("run_script start (%d chars)", len(script))
        try:
            cursor = connection.cursor()
            cursor.execute(script)
            last: list[tuple[str, int]] = []
            while True:
                if cursor.description:
                    last = [tuple(row) for row in cursor.fetchall()]
                if not cursor.nextset():
                    break
            _trace.info(
                "run_script ok ms=%d tables=%d",
                (time.perf_counter() - started) * 1000,
                len(last),
            )
            return last
        except pyodbc.Error as error:
            _trace.error("run_script FAILED: %s", brief(error, 200))
            raise
        finally:
            connection.close()
