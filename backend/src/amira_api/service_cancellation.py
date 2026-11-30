"""Idempotent refunds for pre-start service cancellation.

The caller authenticates ownership and locks the service row, serializing with start and assignment.
Trip membership is intentionally preserved: cancelling a service never cancels its shared route.
"""
from collections.abc import Callable
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.clock import utc_now
from amira_api.models import Pago, Reembolso, Servicio
from amira_api.payment_provider import RefundProvider, SIMULATED_PROVIDER_NAME
from amira_api.refund_service import captured_id_for_refund, execute_refund


def cancel_service(session: Session, service_id: UUID, actor: Literal["customer", "provider", "admin"],
                   *, resolve_provider: Callable[[str], RefundProvider], expected_payment_id: UUID | None = None) -> bool:
    service = session.execute(
        select(Servicio).where(Servicio.id == service_id).with_for_update().execution_options(populate_existing=True)
    ).scalar_one()
    if service.status == "cancelled":
        return False
    if service.status != "confirmed" or service.starts_at is not None:
        raise HTTPException(status_code=409, detail="Only confirmed services that have not started can be cancelled.")
    payment = approved_refundable_payment(session, service)
    if expected_payment_id is not None and payment.id != expected_payment_id:
        raise HTTPException(409, "El pago seleccionado no corresponde al servicio.")
    provider = resolve_provider(payment.provider)
    key = f"service:{service.id}:cancellation"
    refunded, retained = cancellation_amounts(payment.amount, actor, payment.provider)
    if payment.provider != SIMULATED_PROVIDER_NAME:
        statuses = ("failed", "pending", "rejected") if actor == "admin" else ("failed", "pending")
        previous = session.scalar(select(Reembolso).where(
            Reembolso.payment_id == payment.id, Reembolso.status.in_(statuses),
            Reembolso.idempotency_key.startswith(key + ":"),
        ).order_by(Reembolso.status == "rejected", Reembolso.created_at.desc(), Reembolso.id.desc()).limit(1))
        if previous is not None:
            previous_key = previous.idempotency_key.split(":attempt:")[0]
            refunded, retained = previous.amount, payment.amount - previous.amount
            original = previous_key.rsplit(":", 1)[-1]
            if original in {"customer", "provider", "admin"}:
                actor = original
            elif retained > 0:
                actor = "customer"
        if previous is None or previous.status == "rejected":
            # Reuse the amount, not the terminal provider attempt.
            key = f"{key}:{payment.id}:{refunded:.0f}"
        else:
            key = previous_key
    now = utc_now()
    execute_refund(session, provider, payment, refunded, key=key, now=now, service_id=service_id,
                   captured_payment_id=captured_id_for_refund(session, payment))
    if service.status == "cancelled":
        return False
    mark_cancelled(service, actor, refunded, retained, now, simulated=payment.provider == SIMULATED_PROVIDER_NAME)
    session.flush()
    return True


def cancellation_amounts(amount: Decimal, actor: str, provider: str) -> tuple[Decimal, Decimal]:
    precision = Decimal("1") if provider == "mercado_pago" else Decimal("0.0001")
    retained = (amount * Decimal("0.10")).quantize(precision, rounding=ROUND_HALF_UP) if actor == "customer" else Decimal(0)
    return amount - retained, retained


def approved_refundable_payment(session: Session, service: Servicio) -> Pago:
    payments = session.scalars(
        select(Pago).where(Pago.quotation_id == service.accepted_quotation_id, Pago.status == "approved")
        .order_by(Pago.id).with_for_update()
    ).all()
    if len(payments) != 1:
        raise HTTPException(status_code=409, detail="A single approved payment is required for cancellation.")
    payment = payments[0]
    if payment.provider not in {SIMULATED_PROVIDER_NAME, "mercado_pago"} or payment.currency != "CLP":
        raise HTTPException(status_code=503, detail="El proveedor del reembolso no está disponible.")
    return payment


def mark_cancelled(service: Servicio, actor: Literal["customer", "provider", "admin"], refunded: Decimal, retained: Decimal, now, *, simulated: bool = True) -> None:
    service.status = "cancelled"
    service.cancelled_at = now
    service.cancelled_by = actor
    service.cancellation_simulated = simulated
    service.cancellation_refunded_amount = refunded
    service.cancellation_retained_amount = retained
