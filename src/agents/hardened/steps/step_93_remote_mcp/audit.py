"""JSON Lines security audit records for authorization decisions.

Locally the records are appended to a file. Inside an Azure Functions host the
package is read-only and the host keeps no files, so each record is written to
the log stream instead (prefixed ``AUDIT``), where Application Insights collects it.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents.hardened.steps.step_93_remote_mcp.auth import EntraPrincipal

_write_lock = threading.Lock()
_audit_log = logging.getLogger("trace.audit")


def _in_functions() -> bool:
    return bool(
        os.getenv("FUNCTIONS_CUSTOMHANDLER_PORT") or os.getenv("FUNCTIONS_WORKER_RUNTIME")
    )


def write_authorization_event(
    principal: EntraPrincipal,
    *,
    tool: str,
    resource: str,
    decision: str,
    correlation_id: str,
) -> None:
    event: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "caller_oid": principal.object_id,
        "client_id": principal.client_id,
        "tool": tool,
        "resource": resource,
        "decision": decision,
        "correlation_id": correlation_id,
    }

    if _in_functions():
        _audit_log.info("AUDIT %s", json.dumps(event, sort_keys=True))
        return

    path = Path(
        os.getenv(
            "AUTHORIZATION_AUDIT_LOG",
            "data/attack-logs/hardened-step-93-remote-mcp.jsonl",
        )
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with _write_lock, path.open("a", encoding="utf-8") as audit_file:
        audit_file.write(json.dumps(event, sort_keys=True) + "\n")