"""Response models for the provider account statement (estado de cuenta)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from amira_api.public_schemas import PublicResponse

StatementState = Literal["pagado", "por_liberar", "retenido", "reembolsado"]


class StatementRow(PublicResponse):
    service_id: UUID
    service_at: datetime | None
    service_type_name: str
    origin_commune: str | None
    destination_commune: str | None
    paid_at: datetime
    collected: int
    commission: int
    transferred: int
    refunded: int
    payout_date: datetime | None
    state: StatementState
    # True while commission and transferred are projections from the current commission setting, not stored records.
    estimated: bool


class StatementTotals(PublicResponse):
    collected: int
    commission: int
    transferred: int
    pending_release: int
    withheld: int


class StatementPage(PublicResponse):
    items: list[StatementRow]
    total: int
    limit: int
    offset: int
    totals: StatementTotals
