"""Response model for the payout settlement statement (rendición). Informational, never a tax document."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from amira_api.public_schemas import PublicResponse


class SettlementCollected(PublicResponse):
    amount: int
    boleta_folio: int | None
    issuer_name: str | None
    issuer_tax_id: str | None


class SettlementCommission(PublicResponse):
    folio: int
    net: int
    iva: int
    total: int
    issued_at: datetime


class SettlementTransferred(PublicResponse):
    amount: int
    reference: str
    status: str
    date: datetime | None
    bank: str | None
    account_type: str | None
    account_number_masked: str
    holder_rut: str | None


class PayoutSettlementView(PublicResponse):
    service_id: UUID
    currency: Literal["CLP"]
    simulated: Literal[True]
    carrier_name: str
    carrier_tax_id: str | None
    collected: SettlementCollected
    commission: SettlementCommission | None
    transferred: SettlementTransferred
    reconciled: bool
