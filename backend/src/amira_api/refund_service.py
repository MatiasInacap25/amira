"""Execute a recorded refund against a captured transaction, never a checkout preference."""

from datetime import datetime
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.models import Pago, PaymentProviderTransaction, Reembolso, Servicio
from amira_api.payment_provider import RefundProvider, RefundError, SIMULATED_PROVIDER_NAME


def trip_refund_key(payment_id: UUID) -> str:
    return f"payment:{payment_id}:shared-trip-capacity"


def ensure_no_unresolved_refund(session: Session, service_id: UUID) -> None:
    # Called under the service lock. A durable external intent fences new work across the intent commit.
    blocked = session.scalar(select(Reembolso.id).join(Pago, Pago.id == Reembolso.payment_id).where(
        Pago.quotation_id == select(Servicio.accepted_quotation_id).where(Servicio.id == service_id).scalar_subquery(),
        Reembolso.provider == "mercado_pago",
        Reembolso.status.in_(("pending", "failed")),
    ).limit(1))
    if blocked is not None:
        raise HTTPException(409, "Hay un reembolso pendiente de resolución para este servicio.")


def captured_id_for_refund(session: Session, payment: Pago) -> str:
    if payment.provider == SIMULATED_PROVIDER_NAME:
        return payment.provider_payment_id
    saved = session.scalar(select(Reembolso.captured_payment_id).where(Reembolso.payment_id == payment.id))
    if saved:
        return saved
    captures = session.scalars(select(PaymentProviderTransaction.provider_transaction_id).where(
        PaymentProviderTransaction.payment_id == payment.id,
        (PaymentProviderTransaction.status == "approved") | PaymentProviderTransaction.status.is_(None),
    ).limit(2)).all()
    if len(captures) != 1:
        raise HTTPException(409, "No se pudo identificar de forma segura la transacción que debe reembolsarse.")
    return captures[0]


def execute_refund(
    session: Session, provider: RefundProvider, payment: Pago, amount: Decimal, *, key: str,
    captured_payment_id: str, now: datetime, service_id: UUID | None = None, claim_id: UUID | None = None,
) -> Reembolso | None:
    """Persist an external intent before transport. The caller commits success with its domain transition."""
    if payment.provider != provider.name or payment.currency != "CLP":
        raise HTTPException(503, "El proveedor del reembolso no está disponible.")
    if amount == 0:
        return None
    if amount < 0 or amount > payment.amount:
        raise HTTPException(409, "El monto del reembolso no es válido.")
    payment_id = payment.id
    simulated = provider.name == SIMULATED_PROVIDER_NAME

    def lock_payment() -> None:
        session.execute(select(Pago.id).where(Pago.id == payment_id).with_for_update()).scalar_one()

    def read_intent() -> Reembolso | None:
        rows = session.scalars(select(Reembolso).where(Reembolso.payment_id == payment_id).limit(2)
                               .with_for_update().execution_options(populate_existing=True)).all()
        if len(rows) > 1:
            raise HTTPException(409, "Este pago ya tiene más de un reembolso registrado.")
        return rows[0] if rows else None

    lock_payment()
    intent = read_intent()
    if intent is not None and (
        (intent.provider, intent.idempotency_key, intent.amount) != (provider.name, key, amount)
        or intent.captured_payment_id not in (None, captured_payment_id)
    ):
        raise HTTPException(409, "Este pago ya tiene otro reembolso registrado.")
    if intent is not None and intent.status == "approved":
        return intent
    if intent is None:
        refund_id = uuid4()
        intent = Reembolso(id=refund_id, payment_id=payment_id, provider=provider.name,
                           provider_refund_id=f"pending:{refund_id}", idempotency_key=key,
                           captured_payment_id=captured_payment_id, claim_id=claim_id,
                           amount=amount, currency=payment.currency, status="pending")
        session.add(intent)
        if not simulated:
            session.commit()
            # Preserve the service -> payment lock order used by cancellation and claims.
            if service_id is not None:
                session.execute(select(Servicio.id).where(Servicio.id == service_id).with_for_update()).scalar_one()
            lock_payment()
            intent = read_intent()
            if intent.status == "approved":
                return intent
    provider_key = key if simulated else str(uuid5(NAMESPACE_URL, f"amira:refund:{key}"))
    try:
        # An explicit amount also prevents reclaiming more than the recorded intent.
        result = provider.refund(captured_payment_id, amount, idempotency_key=provider_key)
    except RefundError as error:
        intent.status = "failed"
        intent.failure_reason = error.kind
        session.commit()
        raise HTTPException(503, "No pudimos confirmar el reembolso. Inténtalo nuevamente o contacta a soporte.") from None
    intent.provider_refund_id = result.provider_refund_id
    intent.status = result.status
    intent.failure_reason = None
    if result.status != "approved":
        session.commit()
        raise HTTPException(503, "El reembolso está pendiente de confirmación.")
    intent.confirmed_at = now
    return intent
