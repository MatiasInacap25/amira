"""Provider account statement: one row per paid service with what was collected, the commission and the transfer.

Released payouts read their amounts from the stored settlement (``payout_settlement``), never from the current
commission setting. Services not released yet show an estimate from ``commission_for`` flagged ``estimated``.

Totals: ``collected`` sums every row; ``commission`` and ``transferred`` sum released payouts only; ``pending_release``
and ``withheld`` sum the estimated transfer of the ``por_liberar`` and ``retenido`` rows.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from amira_api.models import Desembolso, Pago, Reclamo, Reembolso, Servicio
from amira_api.payment_service import APPROVED
from amira_api.payout_service import RELEASED, commission_for
from amira_api.payout_settlement import settlement_for_payout
from amira_api.provider_statement_schemas import StatementRow, StatementTotals
from amira_api.service_views import CLAIM_OPEN, service_rows
from amira_api.settings import get_settings

SANTIAGO = ZoneInfo("America/Santiago")
# Upper bound of rows read for one statement; each released row reads its stored settlement.
MAX_STATEMENT_ROWS = 2000
REFUND_APPROVED = "approved"


def period_bounds(date_from: date | None, date_to: date | None) -> tuple[datetime | None, datetime | None]:
    """Inclusive Santiago calendar days as a half-open [start, end) interval."""
    start = datetime.combine(date_from, time.min, SANTIAGO) if date_from else None
    end = datetime.combine(date_to + timedelta(days=1), time.min, SANTIAGO) if date_to else None
    return (start and start.astimezone(timezone.utc)), (end and end.astimezone(timezone.utc))


def _paid_at():
    return func.coalesce(Pago.confirmed_at, Pago.created_at)


def _refunds_by_payment(session: Session, payment_ids: list[UUID]) -> dict[UUID, int]:
    if not payment_ids:
        return {}
    rows = session.execute(
        select(Reembolso.payment_id, func.sum(Reembolso.amount))
        .where(Reembolso.payment_id.in_(payment_ids), Reembolso.status == REFUND_APPROVED)
        .group_by(Reembolso.payment_id)
    ).all()
    return {payment_id: int(total) for payment_id, total in rows}


def _released_by_payment(session: Session, payment_ids: list[UUID]) -> dict[UUID, Desembolso]:
    if not payment_ids:
        return {}
    payouts = session.scalars(
        select(Desembolso).where(Desembolso.payment_id.in_(payment_ids), Desembolso.status == RELEASED)
        .order_by(Desembolso.created_at, Desembolso.id)
    ).all()
    released: dict[UUID, Desembolso] = {}
    for payout in payouts:
        released.setdefault(payout.payment_id, payout)
    return released


def _claim_services(session: Session, service_ids: list[UUID]) -> set[UUID]:
    if not service_ids:
        return set()
    return set(session.scalars(
        select(Reclamo.service_id).where(Reclamo.service_id.in_(service_ids), Reclamo.status == CLAIM_OPEN)
    ))


def _row(session: Session, record, refunded: int, payout: Desembolso | None, held: bool, percent: int) -> StatementRow:
    amount = int(record["payment_amount"])
    common = dict(
        service_id=record["service_id"], service_at=record["service_at"], service_type_name=record["service_type_name"],
        origin_commune=record["origin_commune"], destination_commune=record["destination_commune"],
        paid_at=record["paid_at"], refunded=refunded,
    )
    if payout is not None:
        settled = settlement_for_payout(session, payout)
        transferred = settled.transferred.amount
        commission = settled.commission.total if settled.commission else settled.collected.amount - transferred
        return StatementRow(
            **common, collected=settled.collected.amount, commission=commission, transferred=transferred,
            payout_date=settled.transferred.date, state="pagado", estimated=False,
        )
    if refunded >= amount:
        return StatementRow(
            **common, collected=0, commission=0, transferred=0, payout_date=None, state="reembolsado", estimated=False,
        )
    base = amount - refunded
    commission = int(commission_for(Decimal(base), percent))
    state = "retenido" if held or record["status"] == "disputed" else "por_liberar"
    return StatementRow(
        **common, collected=amount, commission=commission, transferred=base - commission, payout_date=None,
        state=state, estimated=True,
    )


def statement_rows(
    session: Session, profile_id: UUID, date_from: date | None, date_to: date | None
) -> list[StatementRow]:
    start, end = period_bounds(date_from, date_to)
    paid_at = _paid_at()
    conditions = [Servicio.profile_id == profile_id, Pago.status == APPROVED]
    if start is not None:
        conditions.append(paid_at >= start)
    if end is not None:
        conditions.append(paid_at < end)
    statement = (
        service_rows(*conditions)
        .join(Pago, Pago.quotation_id == Servicio.accepted_quotation_id)
        .add_columns(Pago.id.label("payment_id"), Pago.amount.label("payment_amount"), paid_at.label("paid_at"))
        .order_by(paid_at.desc(), Servicio.id.desc())
        .limit(MAX_STATEMENT_ROWS)
    )
    records = session.execute(statement).mappings().all()
    payment_ids = [record["payment_id"] for record in records]
    refunds = _refunds_by_payment(session, payment_ids)
    released = _released_by_payment(session, payment_ids)
    held = _claim_services(session, [record["service_id"] for record in records])
    percent = get_settings().payout_commission_percent
    return [
        _row(session, record, refunds.get(record["payment_id"], 0), released.get(record["payment_id"]),
             record["service_id"] in held, percent)
        for record in records
    ]


def statement_totals(rows: list[StatementRow]) -> StatementTotals:
    return StatementTotals(
        collected=sum(row.collected for row in rows),
        commission=sum(row.commission for row in rows if row.state == "pagado"),
        transferred=sum(row.transferred for row in rows if row.state == "pagado"),
        pending_release=sum(row.transferred for row in rows if row.state == "por_liberar"),
        withheld=sum(row.transferred for row in rows if row.state == "retenido"),
    )
