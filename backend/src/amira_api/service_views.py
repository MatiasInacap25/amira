"""Query and shaping logic for contracted services, shared by the customer and provider routes.

Callers add their own visibility filter to ``service_rows``; the page total and the page items use the
same relation, so the total never counts a service the item query cannot return.
"""

from typing import Literal
from uuid import UUID

from datetime import timedelta

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session, aliased

from amira_api.clock import as_utc, utc_now
from amira_api.evidence_storage import EvidenceStorage
from amira_api.models import (
    Commune,
    Region,
    Conductor,
    Cotizacion,
    Desembolso,
    FormularioServicio,
    Perfil,
    Reclamo,
    Servicio,
    ServicioAsignacion,
    TipoServicio,
    Usuario,
    Valoracion,
    Vehiculo,
)
from amira_api.provider_service_schemas import (
    AmountBreakdownView,
    CustomerServiceRating,
    DeliveryPhotoUrl,
    ServiceAssignment,
    ServiceCancellation,
    ServiceDetail,
    ServiceListItem,
    TowedVehicleView,
)
from amira_api.merchandise_document import MERCHANDISE_SLUG
from amira_api.service_rules import WAYBILL_EXEMPT_SLUGS
from amira_api.settings import get_settings
from amira_api.tax import amount_breakdown

DELIVERY_PHOTO_LINK_MESSAGE = "The delivery photo could not be retrieved. Try again."
PROVIDER_FALLBACK_NAME = "Prestador"
CUSTOMER_FALLBACK_NAME = "Cliente"
CLAIM_OPEN = "open"
ViewerRole = Literal["customer", "provider"]

_provider_owner = aliased(Usuario)
_customer = aliased(Usuario)
_origin_commune = aliased(Commune)
_destination_commune = aliased(Commune)
_origin_region = aliased(Region)
_destination_region = aliased(Region)


def provider_display_name(kind: str, profile_name: str | None, first_name: str | None, last_name: str | None) -> str:
    """Return a non-empty provider name; independent drivers use their real name, never the profile handle."""
    if kind == "independent_driver":
        name = " ".join(part.strip() for part in (first_name, last_name) if part and part.strip())
    else:
        name = (profile_name or "").strip()
    return name or PROVIDER_FALLBACK_NAME


def form_or_quotation_address(form_column, quotation_column):
    """The request form's address when it has text, else the accepted quotation's.

    An empty form value counts as missing, so the list and the detail always agree on the same address.
    """
    return func.coalesce(func.nullif(form_column, ""), quotation_column)


def _service_relation(statement: Select) -> Select:
    return (
        statement.select_from(Servicio)
        .join(Cotizacion, Cotizacion.id == Servicio.accepted_quotation_id)
        .join(FormularioServicio, FormularioServicio.id == Servicio.form_id)
        .join(TipoServicio, TipoServicio.id == FormularioServicio.service_type_id)
        .join(Perfil, Perfil.id == Servicio.profile_id)
        .join(_provider_owner, _provider_owner.id == Perfil.owner_user_id)
        .join(_customer, _customer.id == Servicio.customer_id)
        .outerjoin(_origin_commune, _origin_commune.code == FormularioServicio.origin_commune_code)
        .outerjoin(_destination_commune, _destination_commune.code == FormularioServicio.destination_commune_code)
        .outerjoin(_origin_region, _origin_region.code == _origin_commune.region_code)
        .outerjoin(_destination_region, _destination_region.code == _destination_commune.region_code)
    )


def open_claim_exists():
    """True while the service has a claim that is still open. Correlated to the enclosing ``Servicio``."""
    return exists().where(Reclamo.service_id == Servicio.id, Reclamo.status == CLAIM_OPEN)


def payout_released_exists():
    """True once a payout (``Desembolso``) exists for the service. Correlated to the enclosing ``Servicio``."""
    return exists().where(Desembolso.service_id == Servicio.id)


def service_count(*conditions) -> Select:
    return _service_relation(select(func.count(Servicio.id))).where(*conditions)


def service_rows(*conditions) -> Select:
    assignment_count = (
        select(func.count(ServicioAsignacion.id))
        .where(ServicioAsignacion.service_id == Servicio.id)
        .correlate(Servicio)
        .scalar_subquery()
    )
    return _service_relation(
        select(
            Servicio.id.label("service_id"),
            Servicio.status.label("status"),
            TipoServicio.name.label("service_type_name"),
            TipoServicio.slug.label("service_type_slug"),
            Servicio.service_at.label("service_at"),
            Servicio.amount.label("amount"),
            Cotizacion.currency.label("currency"),
            Cotizacion.chat_id.label("chat_id"),
            _origin_commune.name.label("origin_commune"),
            _destination_commune.name.label("destination_commune"),
            _origin_region.name.label("origin_region"),
            _destination_region.name.label("destination_region"),
            form_or_quotation_address(FormularioServicio.origin, Cotizacion.origin).label("origin_address"),
            form_or_quotation_address(FormularioServicio.destination, Cotizacion.destination).label("destination_address"),
            Servicio.is_exclusive.label("is_exclusive"),
            Servicio.trip_id.label("shared_trip_id"),
            Servicio.description.label("description"),
            Servicio.created_at.label("created_at"),
            Servicio.starts_at.label("started_at"),
            Servicio.cancelled_at.label("cancelled_at"),
            Servicio.cancelled_by.label("cancelled_by"),
            Servicio.cancellation_simulated.label("cancellation_simulated"),
            Servicio.cancellation_refunded_amount.label("cancellation_refunded_amount"),
            Servicio.cancellation_retained_amount.label("cancellation_retained_amount"),
            Servicio.completed_at.label("completed_at"),
            Servicio.payout_deadline_at.label("payout_deadline_at"),
            Servicio.delivery_evidence_key.label("delivery_evidence_key"),
            Servicio.merchandise_document_uploaded_at.label("merchandise_document_uploaded_at"),
            FormularioServicio.towed_vehicle_make.label("towed_vehicle_make"),
            FormularioServicio.towed_vehicle_model.label("towed_vehicle_model"),
            FormularioServicio.towed_vehicle_plate.label("towed_vehicle_plate"),
            Servicio.customer_consent_at.label("customer_consent_at"),
            payout_released_exists().label("payout_released"),
            # A claim moves the service to disputed and only claims do; resolution is out of scope. Reading the status
            # keeps the shared detail query free of a Reclamo join, so detail views never depend on that table.
            (Servicio.status == "disputed").label("claim_open"),
            Perfil.kind.label("provider_kind"),
            Perfil.name.label("profile_name"),
            _provider_owner.first_name.label("owner_first_name"),
            _provider_owner.last_name.label("owner_last_name"),
            _customer.first_name.label("customer_first_name"),
            assignment_count.label("assignment_count"),
            Valoracion.rating.label("rating_value"),
            Valoracion.comment.label("rating_comment"),
            Valoracion.created_at.label("rating_created_at"),
        )
    ).outerjoin(Valoracion, Valoracion.service_id == Servicio.id).where(*conditions)


def _counterpart_name(row, viewer_role: ViewerRole) -> str:
    if viewer_role == "customer":
        return provider_display_name(
            row["provider_kind"], row["profile_name"], row["owner_first_name"], row["owner_last_name"]
        )
    return (row["customer_first_name"] or "").strip() or CUSTOMER_FALLBACK_NAME


def _list_fields(row, viewer_role: ViewerRole) -> dict:
    return {
        "service_id": row["service_id"],
        "status": row["status"],
        "service_type_name": row["service_type_name"],
        "service_at": row["service_at"],
        "amount": int(row["amount"]) if row["amount"] is not None else None,
        "currency": row["currency"],
        "origin_commune": row["origin_commune"],
        "destination_commune": row["destination_commune"],
        "is_exclusive": row["is_exclusive"],
        "counterpart_name": _counterpart_name(row, viewer_role),
        "assignment_count": row["assignment_count"],
    }


def shape_list_item(row, viewer_role: ViewerRole) -> ServiceListItem:
    return ServiceListItem(**_list_fields(row, viewer_role))


def load_assignments(session: Session, service_id: UUID) -> list[ServiceAssignment]:
    rows = session.execute(
        select(
            Conductor.id.label("driver_id"),
            Usuario.first_name.label("driver_first_name"),
            Vehiculo.id.label("vehicle_id"),
            Vehiculo.brand.label("brand"),
            Vehiculo.model.label("model"),
            Vehiculo.plate.label("plate"),
        )
        .select_from(ServicioAsignacion)
        .join(Conductor, Conductor.id == ServicioAsignacion.driver_id)
        .join(Usuario, Usuario.id == Conductor.user_id)
        .join(Vehiculo, Vehiculo.id == ServicioAsignacion.vehicle_id)
        .where(ServicioAsignacion.service_id == service_id)
        .order_by(ServicioAsignacion.assigned_at, ServicioAsignacion.id)
    ).mappings().all()
    return [
        ServiceAssignment(
            driver_id=row["driver_id"],
            driver_first_name=row["driver_first_name"],
            vehicle_id=row["vehicle_id"],
            vehicle_label=f"{row['brand']} {row['model']}".strip(),
            plate=row["plate"],
        )
        for row in rows
    ]


def _customer_actions(row, viewer_role: ViewerRole) -> tuple[bool, bool]:
    """(can_claim, can_consent) for the viewer. Mirrors the rules enforced by the customer claim and consent routes."""
    if viewer_role != "customer" or row["payout_released"]:
        return False, False
    if row["status"] != "completed" or row["claim_open"] or row["customer_consent_at"] is not None:
        return False, False
    deadline = row["payout_deadline_at"]
    within_window = deadline is not None and utc_now() < as_utc(deadline)
    return within_window, True


def _amount_breakdown(amount, viewer_role: ViewerRole) -> AmountBreakdownView | None:
    if amount is None:
        return None
    breakdown = amount_breakdown(int(amount), get_settings().payout_commission_percent)
    if viewer_role != "provider":
        return AmountBreakdownView(total=breakdown.total, net=breakdown.net, iva=breakdown.iva)
    return AmountBreakdownView(
        total=breakdown.total,
        net=breakdown.net,
        iva=breakdown.iva,
        commission=breakdown.commission,
        commission_net=breakdown.commission_net,
        commission_iva=breakdown.commission_iva,
        carrier_amount=breakdown.carrier_amount,
    )


def _customer_rating(row) -> CustomerServiceRating | None:
    """The customer's rating of the service, or None. ``service_rows`` joins at most one rating per service."""
    if row.get("rating_value") is None:
        return None
    return CustomerServiceRating(
        rating=row["rating_value"],
        comment=row["rating_comment"],
        created_at=row["rating_created_at"],
    )


def _towed_vehicle(row) -> TowedVehicleView | None:
    if not row.get("towed_vehicle_plate"):
        return None
    return TowedVehicleView(make=row["towed_vehicle_make"], model=row["towed_vehicle_model"], plate=row["towed_vehicle_plate"])


def shape_detail(
    row,
    viewer_role: ViewerRole,
    *,
    can_manage: bool,
    viewer_assigned: bool,
    assignments: list[ServiceAssignment],
) -> ServiceDetail:
    can_claim, can_consent = _customer_actions(row, viewer_role)
    return ServiceDetail(
        **_list_fields(row, viewer_role),
        chat_id=row["chat_id"],
        description=row["description"],
        origin_region=row["origin_region"],
        destination_region=row["destination_region"],
        origin_address=row["origin_address"],
        destination_address=row["destination_address"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        payout_deadline_at=row["payout_deadline_at"],
        viewer_role=viewer_role,
        can_manage=can_manage,
        can_cancel=(viewer_role == "customer" or can_manage) and row["status"] == "confirmed" and row["started_at"] is None,
        cancellation=ServiceCancellation(
            cancelled_at=row["cancelled_at"],
            cancelled_by=row["cancelled_by"],
            simulated=row.get("cancellation_simulated") is not False,
            refunded_amount=row["cancellation_refunded_amount"],
            retained_amount=row["cancellation_retained_amount"],
        ) if row["cancelled_at"] is not None else None,
        viewer_assigned=viewer_assigned,
        delivery_photo_available=row["delivery_evidence_key"] is not None,
        waybill_required=row.get("service_type_slug") not in WAYBILL_EXEMPT_SLUGS,
        towed_vehicle=_towed_vehicle(row),
        merchandise_document_required=row.get("service_type_slug") == MERCHANDISE_SLUG,
        merchandise_document_uploaded_at=row.get("merchandise_document_uploaded_at"),
        customer_consent_at=row["customer_consent_at"],
        claim_open=bool(row["claim_open"]),
        can_claim=can_claim,
        can_consent=can_consent,
        assignments=assignments,
        shared_trip_id=row["shared_trip_id"] if viewer_role == "provider" else None,
        amount_breakdown=_amount_breakdown(row["amount"], viewer_role),
        rating=_customer_rating(row) if viewer_role == "customer" else None,
    )


def signed_delivery_photo(storage: EvidenceStorage, key: str, ttl_seconds: int) -> DeliveryPhotoUrl:
    """A short-lived read URL for the completion photo. The key itself never leaves the server."""
    return DeliveryPhotoUrl(
        url=storage.create_signed_url(key, ttl_seconds),
        expires_at=utc_now() + timedelta(seconds=ttl_seconds),
    )
