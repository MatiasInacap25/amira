"""Payment rules: starting a payment for a quotation and applying a provider confirmation.

This module depends only on the PaymentProvider port. Adapters are chosen by the composition root (payment_routes).
Every state change runs in one transaction under row locks, and a confirmation is idempotent on the provider
payment: a replay with the same status returns the stored result, and a conflicting status is refused.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from amira_api.models import Chat, Cotizacion, Pago, Servicio, PaymentProviderTransaction
from amira_api.payment_provider import SIMULATED_PROVIDER_NAME, PaymentProvider
from amira_api.refund_service import execute_refund, trip_refund_key
from amira_api.quotation_service import PENDING, chat_is_settled, effective_status
from amira_api.realtime import ChatEventKind, publish_chat_event
from amira_api.shared_trip_service import SharedTripCapacityConflict, SharedTripConflict, link_join_request_stops
from amira_api.tax_document_service import issue_boleta

APPROVED = "approved"
REJECTED = "rejected"
REFUNDED = "refunded"
IN_PROGRESS = "pending"


class PaymentConflict(Exception):
    """The quotation or payment is not in a state that allows the operation. The message is user-facing Spanish."""


class PaymentNotFound(Exception):
    pass


class ConfirmationRefused(Exception):
    """The provider signature does not match the confirmation."""


def start_payment(session: Session, provider: PaymentProvider, quotation_id: UUID, now: datetime) -> tuple[Pago, str]:
    """Create the payment attempt for a pending quotation, or return the one already in progress."""
    quotation = session.execute(
        select(Cotizacion).where(Cotizacion.id == quotation_id).with_for_update()
    ).scalar_one()
    if effective_status(quotation, now) != PENDING:
        raise PaymentConflict("La cotización ya no está pendiente.")
    if chat_is_settled(session, quotation.chat_id):
        raise PaymentConflict("Este chat ya tiene una cotización pagada.")

    in_progress = session.execute(
        select(Pago)
        .where(Pago.quotation_id == quotation.id, Pago.status == IN_PROGRESS)
        .order_by(Pago.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    customer_id = session.get(Chat, quotation.chat_id).form.customer_id
    if in_progress is not None:
        if in_progress.provider != provider.name:
            raise PaymentConflict("El pago existente usa otro proveedor.")
        return in_progress, provider.checkout_url(in_progress.id, in_progress.provider_payment_id, customer_id)

    # Attempts are numbered per quotation, so a new attempt after a rejection gets a new idempotency key.
    attempts = session.execute(
        select(func.count()).select_from(Pago).where(Pago.quotation_id == quotation.id)
    ).scalar_one()
    payment = Pago(
        id=uuid4(),
        quotation_id=quotation.id,
        provider=provider.name,
        provider_payment_id=provider.new_provider_payment_id() if provider.name != "mercado_pago" else "pending",
        idempotency_key=f"quotation:{quotation.id}:attempt:{attempts + 1}",
        amount=quotation.amount,
        currency="CLP",
        status=IN_PROGRESS,
        created_at=now,
        updated_at=now,
    )
    if provider.name == "mercado_pago":
        payment.provider_payment_id, checkout_url = provider.create_checkout(payment.id, payment.amount)
    else:
        checkout_url = provider.checkout_url(payment.id, payment.provider_payment_id, customer_id)
    session.add(payment)
    session.commit()
    session.refresh(payment)
    return payment, checkout_url


def _closed_quotation_reason(quotation: Cotizacion, now: datetime) -> str:
    status = effective_status(quotation, now)
    if status == "expired":
        return "La cotización venció; el pago no se aplicó."
    if status == "superseded":
        return "La cotización fue reemplazada por otra; el pago no se aplicó."
    return "La cotización ya no está pendiente; el pago no se aplicó."


def consume_checkout_token(session: Session, payment_id: UUID, now: datetime) -> bool:
    """Mark the payment's checkout link as used in one conditional UPDATE. False when it was already used.

    Does not commit: the caller commits together with the confirmation, so a refused confirmation releases the link.
    """
    result = session.execute(
        update(Pago).where(Pago.id == payment_id, Pago.checkout_used_at.is_(None)).values(checkout_used_at=now)
    )
    return result.rowcount == 1


def confirm_payment(
    session: Session,
    provider: PaymentProvider,
    *,
    payment_id: UUID,
    provider_payment_id: str,
    status: str,
    signature: str,
    now: datetime,
    verified: bool = False,
    provider_transaction_id: str | None = None,
) -> Pago:
    """Apply a signed provider result. An approval marks the quotation paid and creates the service atomically."""
    if not verified and not provider.verify_confirmation(payment_id, provider_payment_id, status, signature):
        raise ConfirmationRefused()

    payment = session.execute(select(Pago).where(Pago.id == payment_id).with_for_update()).scalar_one_or_none()
    # A confirmation from another provider is treated as unknown: nothing is applied and nothing is revealed.
    if payment is None or payment.provider_payment_id != provider_payment_id or payment.provider != provider.name:
        raise PaymentNotFound()
    if payment.status != IN_PROGRESS and not (provider.name == "mercado_pago" and payment.status == REJECTED and status == APPROVED):
        if payment.status == status or (payment.status == REFUNDED and status == APPROVED):
            return payment
        raise PaymentConflict("El pago ya tiene un resultado distinto.")

    payment.confirmed_at = now
    payment.updated_at = now
    if status == REJECTED:
        payment.status = REJECTED
        session.commit()
        session.refresh(payment)
        return payment

    quotation = session.execute(
        select(Cotizacion).where(Cotizacion.id == payment.quotation_id).with_for_update()
    ).scalar_one()
    if effective_status(quotation, now) != PENDING:
        # Preserve verified real approvals for manual review; legacy simulator behavior stays unchanged.
        if provider.name == "mercado_pago":
            payment.status = APPROVED
            session.commit()
            session.refresh(payment)
            return payment
        payment.status = REJECTED
        session.commit()
        raise PaymentConflict(_closed_quotation_reason(quotation, now))
    chat = session.get(Chat, quotation.chat_id)
    form = chat.form
    if form.profile_id is None:
        if provider.name == "mercado_pago":
            payment.status = APPROVED
            session.commit()
            session.refresh(payment)
            return payment
        raise PaymentConflict("La solicitud no tiene un prestador asignado.")

    trip_link = None
    if form.requested_trip_id is not None and not form.is_exclusive:
        # A join request links to its trip inside this transaction: the trip row lock and the stop inserts commit with the service.
        # An exclusive request (the customer refused sharing) is paid as a normal request and is not linked.
        try:
            trip_link = link_join_request_stops(
                session,
                trip_id=form.requested_trip_id,
                pickup_address=form.origin or "",
                delivery_address=form.destination or "",
                is_exclusive=form.is_exclusive,
                weight=form.estimated_weight,
                volume=form.estimated_volume,
            )
        except SharedTripConflict as error:
            capture_id = payment.provider_payment_id if provider.name == SIMULATED_PROVIDER_NAME else provider_transaction_id
            if isinstance(error, SharedTripCapacityConflict) and capture_id and provider.name in {SIMULATED_PROVIDER_NAME, "mercado_pago"}:
                # A failed external refund leaves a captured payment for admin retry, never a new service.
                payment.status = APPROVED
                execute_refund(session, provider, payment, payment.amount, now=now,
                               key=trip_refund_key(payment.id), captured_payment_id=capture_id)
                payment.status = REFUNDED
                session.commit()
                session.refresh(payment)
                return payment
            payment.status = APPROVED if provider.name == "mercado_pago" else REJECTED
            session.commit()
            if provider.name == "mercado_pago":
                session.refresh(payment)
                return payment
            raise PaymentConflict(str(error)) from None

    payment.status = APPROVED
    quotation.status = "paid"
    quotation.accepted_at = now
    superseded_ids = session.execute(
        select(Cotizacion.id).where(
            Cotizacion.chat_id == quotation.chat_id, Cotizacion.status == PENDING, Cotizacion.id != quotation.id
        )
    ).scalars().all()
    session.execute(
        update(Cotizacion)
        .where(Cotizacion.chat_id == quotation.chat_id, Cotizacion.status == PENDING, Cotizacion.id != quotation.id)
        .values(status="superseded")
    )
    for superseded_id in superseded_ids:
        publish_chat_event(
            session,
            chat_id=quotation.chat_id,
            actor_id=form.customer_id,
            kind=ChatEventKind.QUOTATION_CHANGED,
            ref_id=superseded_id,
        )
    trip_fields = {}
    if trip_link is not None:
        trip, vehicle, pickup, delivery = trip_link
        trip_fields = {
            "reserved_weight": form.estimated_weight,
            "reserved_volume": form.estimated_volume,
            "trip_id": trip.id,
            "vehicle_id": vehicle.id,
            "pickup_stop_id": pickup.id,
            "delivery_stop_id": delivery.id,
        }
    service = Servicio(
        id=uuid4(),
        profile_id=form.profile_id,
        customer_id=form.customer_id,
        status="confirmed",
        is_exclusive=form.is_exclusive,
        service_at=quotation.service_at,
        description=quotation.description,
        created_at=now,
        amount=quotation.amount,
        payment_confirmed_at=now,
        form_id=form.id,
        accepted_quotation_id=quotation.id,
        **trip_fields,
    )
    session.add(service)
    publish_chat_event(
        session,
        chat_id=quotation.chat_id,
        actor_id=form.customer_id,
        kind=ChatEventKind.QUOTATION_CHANGED,
        ref_id=quotation.id,
    )
    try:
        # The customer's boleta is part of the same approval: it commits with the service or not at all.
        issue_boleta(
            session, service=service, payment=payment, customer=form.customer, carrier=form.selected_profile, now=now
        )
        session.commit()
    except IntegrityError:
        # A concurrent confirmation for the same request won the unique service constraint.
        session.rollback()
        if provider.name == "mercado_pago":
            payment = session.execute(select(Pago).where(Pago.id == payment_id).with_for_update()).scalar_one()
            if provider_transaction_id is not None and session.get(PaymentProviderTransaction, provider_transaction_id) is None:
                session.add(PaymentProviderTransaction(provider_transaction_id=provider_transaction_id, payment_id=payment.id, created_at=now))
            if payment.status in (IN_PROGRESS, REJECTED):
                payment.status = APPROVED
                payment.confirmed_at = now
                payment.updated_at = now
            session.commit()
            return payment
        raise PaymentConflict("La solicitud ya tiene un servicio confirmado.") from None
    session.refresh(payment)
    return payment
