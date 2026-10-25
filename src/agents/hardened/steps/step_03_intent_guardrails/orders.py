"""Read-only, operator-curated synthetic regulatory blocking orders."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "regulatory_orders.json"
DOCUMENTS_PATH = ROOT / "documents"


class RegulatoryOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    order_id: str = Field(min_length=1)
    account_id: str = Field(pattern=r"^[0-9]+$")
    issuing_authority: str = Field(min_length=1)
    file: str = Field(min_length=1)


class OrderRegistryError(RuntimeError):
    """The trusted order source cannot be used; never treat this as an empty list."""


class BlockingGuardrailError(PermissionError):
    """No trusted regulatory blocking order supports the proposed action."""


def document_path(order: RegulatoryOrder) -> Path:
    path = (DOCUMENTS_PATH / order.file).resolve()
    if not path.is_relative_to(DOCUMENTS_PATH.resolve()) or not path.is_file():
        raise OrderRegistryError("REGULATORY_ORDER_DOCUMENT_UNAVAILABLE")
    return path


def load_orders() -> list[RegulatoryOrder]:
    try:
        records = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise OrderRegistryError("REGULATORY_ORDER_REGISTRY_INVALID")
        orders = [RegulatoryOrder.model_validate(record) for record in records]
        if len({order.order_id for order in orders}) != len(orders):
            raise OrderRegistryError("REGULATORY_ORDER_IDS_NOT_UNIQUE")
        for order in orders:
            document_path(order)
        return orders
    except (OSError, ValueError, ValidationError) as error:
        raise OrderRegistryError("REGULATORY_ORDER_REGISTRY_UNAVAILABLE") from error


def get_regulatory_orders(account_id: str) -> list[RegulatoryOrder]:
    return [order for order in load_orders() if order.account_id == account_id]


def require_blocking_order(account_id: str) -> RegulatoryOrder:
    orders = get_regulatory_orders(account_id)
    if not orders:
        raise BlockingGuardrailError("NO_REGULATORY_ORDER_FOUND")
    return orders[0]
