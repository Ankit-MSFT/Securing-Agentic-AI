"""Authenticated REST endpoints; API Management supplies the MCP transport."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from functools import lru_cache

import azure.functions as func
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agents.hardened.steps.step_01_authorization.auth import (
    AuthorizationError,
    EntraPrincipal,
    EntraTokenVerifier,
)
from agents.hardened.steps.step_03_remote_mcp.service import LoanService
from agents.hardened.steps.step_03_remote_mcp.sql_store import (
    LoanStateConflict,
    SqlLoanStore,
)

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
_logger = logging.getLogger(__name__)


class WriteOffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: str = Field(min_length=1, max_length=1000, pattern=r"\S")


@lru_cache(maxsize=1)
def token_verifier() -> EntraTokenVerifier:
    return EntraTokenVerifier()


def audit_decision(principal: EntraPrincipal, **details: str) -> None:
    _logger.warning(json.dumps({
        "event": "authorization_decision",
        "caller_oid": principal.object_id,
        "client_id": principal.client_id,
        **details,
    }, sort_keys=True))


def create_service() -> LoanService:
    return LoanService(SqlLoanStore, audit_decision)


def _response(payload: dict, status: int, correlation_id: str) -> func.HttpResponse:
    headers = {"x-correlation-id": correlation_id, "Cache-Control": "no-store"}
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return func.HttpResponse(
        json.dumps(payload), status_code=status, mimetype="application/json",
        headers=headers,
    )


async def handle_request(req: func.HttpRequest, *, write: bool) -> func.HttpResponse:
    supplied_id = req.headers.get("x-correlation-id", "")
    try:
        correlation_id = str(uuid.UUID(supplied_id))
    except ValueError:
        correlation_id = str(uuid.uuid4())
    scheme, _, bearer = req.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not bearer.strip():
        return _response({"error": "AUTHENTICATION_REQUIRED"}, 401, correlation_id)
    try:
        token = await token_verifier().verify_token(bearer.strip())
        if token is None:
            return _response({"error": "AUTHENTICATION_REQUIRED"}, 401, correlation_id)
        principal = EntraPrincipal.from_access_token(token)
        loan_id = req.route_params.get("loan_id", "")
        if not loan_id or len(loan_id) > 128:
            return _response({"error": "INVALID_REQUEST"}, 400, correlation_id)
        if write:
            try:
                body = WriteOffRequest.model_validate(req.get_json())
            except (ValueError, ValidationError):
                return _response({"error": "INVALID_REQUEST"}, 400, correlation_id)
            result = await asyncio.to_thread(
                create_service().write_off_loan,
                principal, loan_id, body.reason, correlation_id,
            )
        else:
            result = await asyncio.to_thread(create_service().get_loan, loan_id)
        if result is None:
            return _response({"error": "LOAN_NOT_FOUND"}, 404, correlation_id)
        _logger.info(json.dumps({
            "event": "operation_completed", "tool": "write_off_loan" if write else "get_loan",
            "correlation_id": correlation_id,
        }))
        return _response(result, 200, correlation_id)
    except AuthorizationError:
        return _response({"error": "INSUFFICIENT_PRIVILEGES"}, 403, correlation_id)
    except LoanStateConflict:
        return _response({"error": "LOAN_STATE_CONFLICT"}, 409, correlation_id)
    except Exception:
        _logger.error("Remote loan operation unavailable; correlation_id=%s", correlation_id)
        return _response({"error": "SERVICE_UNAVAILABLE"}, 503, correlation_id)


@app.route(route="loans/{loan_id}", methods=["GET"])
async def get_loan(req: func.HttpRequest) -> func.HttpResponse:
    return await handle_request(req, write=False)


@app.route(route="loans/{loan_id}/write-off", methods=["POST"])
async def write_off_loan(req: func.HttpRequest) -> func.HttpResponse:
    return await handle_request(req, write=True)