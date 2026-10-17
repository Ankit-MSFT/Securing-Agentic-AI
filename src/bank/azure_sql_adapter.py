"""Azure SQL connection adapter for Step 2 testing.

This module provides a drop-in replacement for sqlite3 connections,
using pyodbc + Azure Identity for Azure SQL access.
"""

import json
from datetime import datetime, timezone
from typing import Any, Optional

import pyodbc
from azure.identity import DefaultAzureCredential


class AzureSQLRow:
    """Wrapper to mimic sqlite3.Row behavior for Azure SQL pyodbc cursors."""
    
    def __init__(self, cursor_description, row_data):
        self._keys = [desc[0] for desc in cursor_description]
        self._values = row_data
        self._dict = dict(zip(self._keys, self._values))
    
    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._dict[key]
    
    def __getattr__(self, name):
        return self._dict.get(name)
    
    def keys(self):
        return self._keys


class AzureSQLConnection:
    """Wrapper around pyodbc connection to mimic sqlite3.Connection."""
    
    def __init__(self, server: str, database: str, user_email: str):
        self.server = server
        self.database = database
        self.user_email = user_email
        self._conn = None
        self.row_factory = AzureSQLRow
    
    def _connect(self):
        """Establish connection using Entra credentials (ActiveDirectoryInteractive)."""
        if self._conn:
            return
        
        # ActiveDirectoryInteractive works for both federated and managed accounts
        # It will prompt for MFA if required
        
        conn_string = (
            f"DRIVER={{ODBC Driver 18 for SQL Server}};"
            f"SERVER={self.server};"
            f"DATABASE={self.database};"
            f"UID={self.user_email};"
            f"Authentication=ActiveDirectoryInteractive;"
            f"Encrypt=Yes;"
            f"TrustServerCertificate=No;"
        )
        
        try:
            # No PWD needed for Interactive; user will be prompted if needed
            self._conn = pyodbc.connect(conn_string, timeout=10)
        except Exception as e:
            print(f"Connection failed: {e}")
            print(f"Make sure you're using ActiveDirectoryInteractive or provide PWD for ActiveDirectoryPassword")
            raise
        
        # Disable autocommit; rely on explicit commit/rollback
        self._conn.autocommit = False
    
    def execute(self, query: str, params: tuple = ()) -> "AzureSQLCursor":
        """Execute a query and return a cursor."""
        self._connect()
        cursor = self._conn.cursor()
        
        # Convert ? placeholders to ? for pyodbc (same)
        # But handle parameter binding differently
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)
        
        return AzureSQLCursor(cursor, self.row_factory)
    
    def executescript(self, script: str) -> None:
        """Execute multiple SQL statements (for schema creation)."""
        self._connect()
        cursor = self._conn.cursor()
        
        # Split by GO (SQL Server batch separator)
        batches = script.split("GO")
        for batch in batches:
            batch = batch.strip()
            if batch:
                cursor.execute(batch)
        
        self._conn.commit()
        cursor.close()
    
    def executemany(self, query: str, params_list: list) -> None:
        """Execute the same query with multiple parameter sets."""
        self._connect()
        cursor = self._conn.cursor()
        
        for params in params_list:
            cursor.execute(query, params)
        
        self._conn.commit()
        cursor.close()
    
    def commit(self) -> None:
        """Commit the current transaction."""
        if self._conn:
            self._conn.commit()
    
    def rollback(self) -> None:
        """Rollback the current transaction."""
        if self._conn:
            self._conn.rollback()
    
    def close(self) -> None:
        """Close the connection."""
        if self._conn:
            self._conn.close()
            self._conn = None
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()


class AzureSQLCursor:
    """Wrapper around pyodbc cursor to mimic sqlite3.Cursor."""
    
    def __init__(self, cursor, row_factory=None):
        self._cursor = cursor
        self.row_factory = row_factory or AzureSQLRow
        self.description = cursor.description
    
    def execute(self, query: str, params: tuple = ()):
        """Execute a query."""
        if params:
            self._cursor.execute(query, params)
        else:
            self._cursor.execute(query)
        self.description = self._cursor.description
        return self
    
    def executescript(self, script: str):
        """Execute multiple statements."""
        batches = script.split("GO")
        for batch in batches:
            batch = batch.strip()
            if batch:
                self._cursor.execute(batch)
        return self
    
    def executemany(self, query: str, params_list: list):
        """Execute with multiple parameter sets."""
        for params in params_list:
            self._cursor.execute(query, params)
        return self
    
    def fetchone(self):
        """Fetch one row."""
        row = self._cursor.fetchone()
        if row is None:
            return None
        return self.row_factory(self.description, row)
    
    def fetchall(self):
        """Fetch all rows."""
        rows = self._cursor.fetchall()
        return [self.row_factory(self.description, row) for row in rows]
    
    def close(self):
        """Close the cursor."""
        self._cursor.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
