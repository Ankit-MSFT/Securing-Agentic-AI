"""Request-flow tracing for Streamlit -> agent -> MCP server -> SQL.

Every line goes to logs/trace.log and carries ``rid=<id>``. Streamlit creates a
short id per chat turn and sends it to the MCP server in an ``X-Request-Id``
header, so grepping one id shows that turn across all three processes.
Token values are never written, only non-secret claims.

Environment switches: TRACE_LOG=0 turns tracing off; TRACE_LOG=stdout logs to the
console instead of a file (automatic inside an Azure Functions host);
TRACE_TRACEBACK=1 adds full tracebacks to failure lines.
"""

from __future__ import annotations

import contextvars
import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import jwt

LOG_PATH = Path(__file__).resolve().parents[2] / "logs" / "trace.log"
_CONFIGURED = False
_REQUEST_ID: contextvars.ContextVar[str] = contextvars.ContextVar(
    "trace_request_id", default="-"
)


def new_request_id() -> str:
    """Start a new request: create an id and make it current."""
    request_id = uuid.uuid4().hex[:8]
    _REQUEST_ID.set(request_id)
    return request_id


def set_request_id(request_id: str) -> contextvars.Token:
    return _REQUEST_ID.set(request_id)


def reset_request_id(token: contextvars.Token) -> None:
    _REQUEST_ID.reset(token)


def current_request_id() -> str | None:
    request_id = _REQUEST_ID.get()
    return None if request_id == "-" else request_id


def want_traceback() -> bool:
    return os.getenv("TRACE_TRACEBACK") == "1"


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.rid = _REQUEST_ID.get()
        return True


class _QuietMcpHttp(logging.Filter):
    """Drop successful MCP transport lines; the tool lines already cover them."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        ok = "HTTP/1.1 200" in message or "HTTP/1.1 202" in message
        return not ("/mcp" in message and ok)


def running_in_functions() -> bool:
    """True inside an Azure Functions host (custom handler), where disk is not for logs."""
    return bool(
        os.getenv("FUNCTIONS_CUSTOMHANDLER_PORT") or os.getenv("FUNCTIONS_WORKER_RUNTIME")
    )


def get_trace(name: str) -> logging.Logger:
    global _CONFIGURED
    if not _CONFIGURED:
        if os.getenv("TRACE_LOG") == "0":
            handler: logging.Handler = logging.NullHandler()
        else:
            formatter = logging.Formatter(
                "%(asctime)s pid=%(process)d rid=%(rid)s %(name)s %(message)s"
            )
            if running_in_functions() or os.getenv("TRACE_LOG") == "stdout":
                # The Functions host collects stdout (Application Insights); the
                # deployed package is read-only, so no log file there.
                handler = logging.StreamHandler(sys.stdout)
            else:
                LOG_PATH.parent.mkdir(exist_ok=True)
                handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
            handler.setFormatter(formatter)
        handler.addFilter(_RequestIdFilter())
        handler.addFilter(_QuietMcpHttp())
        root = logging.getLogger("trace")
        root.setLevel(logging.DEBUG)
        root.addHandler(handler)
        root.propagate = False
        # Outgoing HTTP calls (model endpoint) show URL and status only.
        for lib in ("httpx", "openai"):
            lib_logger = logging.getLogger(lib)
            lib_logger.setLevel(logging.INFO)
            lib_logger.addHandler(handler)
        _CONFIGURED = True
    return logging.getLogger(f"trace.{name}")


def describe_token(token: str | None) -> dict[str, Any]:
    """Return non-secret identifying claims of a JWT."""
    if not token:
        return {"token": "absent"}
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except Exception as error:
        return {"token": f"not a decodable JWT ({type(error).__name__})"}
    described = {
        "tid": claims.get("tid"),
        "aud": claims.get("aud"),
        "iss": claims.get("iss"),
        "upn": claims.get("upn") or claims.get("preferred_username"),
        "oid": (claims.get("oid") or "")[:8] or None,
        "roles": claims.get("roles"),
        "appid": claims.get("appid") or claims.get("azp"),
        "scp": claims.get("scp"),
    }
    return {key: value for key, value in described.items() if value is not None}


def brief(text: str, limit: int = 90) -> str:
    """Collapse whitespace and truncate, for statements and free text."""
    collapsed = " ".join(str(text).split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"
