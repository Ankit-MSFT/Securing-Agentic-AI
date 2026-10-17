"""Request-flow tracing. Writes to logs/trace.log; never records token values."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import jwt

LOG_PATH = Path(__file__).resolve().parents[2] / "logs" / "trace.log"
_CONFIGURED = False


def get_trace(name: str) -> logging.Logger:
    global _CONFIGURED
    if not _CONFIGURED:
        LOG_PATH.parent.mkdir(exist_ok=True)
        handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s pid=%(process)d %(name)s %(message)s")
        )
        root = logging.getLogger("trace")
        root.setLevel(logging.DEBUG)
        root.addHandler(handler)
        root.propagate = False
        # Outgoing HTTP calls (model endpoint and MCP) show URL and status only.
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
    return {
        "tid": claims.get("tid"),
        "aud": claims.get("aud"),
        "iss": claims.get("iss"),
        "upn": claims.get("upn") or claims.get("preferred_username"),
        "appid": claims.get("appid") or claims.get("azp"),
        "scp": claims.get("scp"),
    }


def env_snapshot(*names: str) -> dict[str, str | None]:
    return {name: os.getenv(name) for name in names}
