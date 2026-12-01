"""Private freight waybills; the service row is the lock for signing and starting."""

from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
import secrets
import unicodedata
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import ConfigDict, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.clock import as_utc, utc_now
from amira_api.models import Commune, FormularioServicio, Servicio, ServiceWaybill, TipoServicio, Usuario, ViajeVehiculo
from amira_api.provider_tax import provider_tax_identity
from amira_api.public_schemas import PublicResponse
from amira_api.service_rules import WAYBILL_EXEMPT_SLUGS

Party = Literal["customer", "provider"]


class WaybillPerson(PublicResponse):
    name: str
    rut: str | None
    address: str | None


class WaybillAssignment(PublicResponse):
    driver: str | None
    plate: str | None


class WaybillContent(PublicResponse):
    customer: WaybillPerson
    carrier: WaybillPerson
    consignee: WaybillPerson
    description: str | None
    weight_kg: Decimal | None
    package_count: int | None
    origin: str | None
    destination: str | None
    delivery_at: datetime | None
    freight_price: Decimal | None
    payer: str
    issue_place: str | None
    issued_at: datetime
    assignments: list[WaybillAssignment]


class WaybillSignature(PublicResponse):
    user_id: UUID
    role: Party
    name: str
    # Frozen with the signature; null when the signer has no national ID stored.
    rut: str | None = None
    signed_at: datetime


class WaybillView(PublicResponse):
    number: str
    content: WaybillContent
    signatures: list[WaybillSignature]
    can_sign: bool
    revision: str
    # Present only once the carta is frozen (first signature).
    verification_hash: str | None = None
    verification_code: str | None = None
    verification_token: str | None = None


class WaybillConsent(PublicResponse):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def visible_service(session: Session, service_id: UUID, *visibility, lock: bool = False) -> Servicio:
    statement = select(Servicio).where(Servicio.id == service_id, *visibility)
    service = session.scalar(statement.with_for_update() if lock else statement)
    if service is None:
        raise HTTPException(404, "No se encontró el servicio.")
    # Assignments can change while the lock statement waits. Recheck on a fresh snapshot under the service lock.
    if lock and session.scalar(select(Servicio.id).where(Servicio.id == service_id, *visibility)) is None:
        raise HTTPException(404, "No se encontró el servicio.")
    return service


def waybill_exempt(session: Session, service_id: UUID) -> bool:
    slug = session.scalar(
        select(TipoServicio.slug)
        .join(FormularioServicio, FormularioServicio.service_type_id == TipoServicio.id)
        .join(Servicio, Servicio.form_id == FormularioServicio.id)
        .where(Servicio.id == service_id)
    )
    return slug in WAYBILL_EXEMPT_SLUGS


def _require_applicable(session: Session, service: Servicio) -> None:
    if waybill_exempt(session, service.id):
        raise HTTPException(404, "Este servicio no requiere carta de porte.")


def _name(person: Usuario) -> str:
    return f"{person.first_name} {person.last_name}"


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def _with_commune(session: Session, address: str | None, code: str | None) -> str | None:
    commune = session.get(Commune, code) if code else None
    if not address or commune is None or _fold(commune.name) in _fold(address):
        return address
    return f"{address}, {commune.name}"


def _crew(session: Session, service: Servicio) -> list[WaybillAssignment]:
    assignments = [
        WaybillAssignment(driver=_name(row.driver.user), plate=row.vehicle.plate)
        for row in service.assignments
    ]
    if not assignments and service.trip_id is not None and service.vehicle_id is not None:
        crew = session.get(ViajeVehiculo, (service.trip_id, service.vehicle_id))
        if crew is not None:
            assignments.append(WaybillAssignment(driver=_name(crew.driver.user), plate=crew.vehicle.plate))
    if not assignments and (service.vehicle is not None or service.contracted_driver is not None):
        assignments.append(WaybillAssignment(
            driver=_name(service.contracted_driver.user) if service.contracted_driver else None,
            plate=service.vehicle.plate if service.vehicle else None,
        ))
    return sorted(assignments, key=lambda row: (row.plate or "", row.driver or ""))


def _content(session: Session, service: Servicio) -> WaybillContent:
    """Frozen part of the waybill; the crew is always read live and never stored (assignments stay empty here)."""
    form, quote, carrier = service.form, service.accepted_quotation, service.provider_profile
    origin = _with_commune(session, quote.origin or form.origin, form.origin_commune_code)
    destination = _with_commune(session, quote.destination or form.destination, form.destination_commune_code)
    delivery_at = (service.delivery_stop.estimated_at if service.delivery_stop else None) or service.service_at or form.requested_at
    carrier_name, carrier_rut = provider_tax_identity(carrier)
    customer_name, customer_rut = _name(service.customer), service.customer.national_id
    return WaybillContent(
        customer=WaybillPerson(name=customer_name, rut=customer_rut, address=origin),
        carrier=WaybillPerson(name=carrier_name or carrier.name, rut=carrier_rut, address=carrier.tax_address),
        consignee=WaybillPerson(name=customer_name, rut=customer_rut, address=destination),
        description=form.description or service.description or quote.description,
        weight_kg=form.estimated_weight if form.estimated_weight and form.estimated_weight > 0 else None,
        package_count=form.package_count,
        origin=origin, destination=destination,
        delivery_at=as_utc(delivery_at) if delivery_at else None,
        freight_price=service.amount if service.amount is not None else quote.amount,
        payer="Pagado por el cargador a través de Amira",
        issue_place=origin, issued_at=as_utc(service.created_at),
        assignments=[],
    )


def _can_sign(service: Servicio, party: Party | None, record: ServiceWaybill | None) -> bool:
    if party is None or service.status != "confirmed" or service.accepted_quotation.status != "paid":
        return False
    return record is None or (record.customer_signature if party == "customer" else record.provider_signature) is None


def snapshot_hash(snapshot: dict) -> str:
    """SHA-256 of the canonical frozen snapshot (sorted keys, compact encoding); the crew is never part of it."""
    frozen = WaybillContent.model_validate(snapshot).model_copy(update={"assignments": []})
    payload = json.dumps(frozen.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def short_code(digest: str) -> str:
    head = digest[:12].upper()
    return f"{head[:4]}-{head[4:8]}-{head[8:]}"


def _signatures(session: Session, record: ServiceWaybill | None) -> list[WaybillSignature]:
    rows = [row for row in (record.customer_signature, record.provider_signature) if row] if record else []
    signatures = [WaybillSignature.model_validate(row) for row in rows]
    for signature, row in zip(signatures, rows):
        if "rut" not in row:  # Signed before the RUT was recorded with the signature.
            signer = session.get(Usuario, signature.user_id)
            signature.rut = signer.national_id if signer else None
    return signatures


def _view(session: Session, service: Servicio, party: Party | None, record: ServiceWaybill | None) -> WaybillView:
    frozen = (WaybillContent.model_validate(record.snapshot) if record else _content(session, service)).model_copy(update={"assignments": []})
    payload = json.dumps(frozen.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    content = frozen.model_copy(update={"assignments": _crew(session, service)})
    revision = sha256(payload.encode()).hexdigest()
    digest = (record.content_hash or revision) if record else None
    return WaybillView(
        number=f"CP-{service.id}", content=content, revision=revision,
        signatures=_signatures(session, record), can_sign=_can_sign(service, party, record),
        verification_hash=digest, verification_code=short_code(digest) if digest else None,
        verification_token=record.verification_token if record else None,
    )


def read_waybill(session: Session, service: Servicio, party: Party | None = None) -> WaybillView:
    _require_applicable(session, service)
    return _view(session, service, party, session.get(ServiceWaybill, service.id))


def sign_waybill(session: Session, service: Servicio, party: Party, user_id: UUID, consent: WaybillConsent) -> WaybillView:
    # The caller acquired the same service lock used by start and assignment changes.
    _require_applicable(session, service)
    if not consent.confirm:
        raise HTTPException(422, "Confirma que firmas la carta de porte.")
    record = session.get(ServiceWaybill, service.id)
    view = _view(session, service, party, record)
    if any(signature.role == party for signature in view.signatures):
        return view
    if not view.can_sign:
        raise HTTPException(409, "Solo se puede firmar la carta de porte de un servicio confirmado y pagado.")
    if consent.revision != view.revision:
        raise HTTPException(409, "La carta de porte cambió. Revísala antes de firmar.")

    if record is None:
        record = ServiceWaybill(
            service_id=service.id, snapshot=view.content.model_copy(update={"assignments": []}).model_dump(mode="json"),
            verification_token=secrets.token_urlsafe(32), content_hash=view.revision,
        )
        session.add(record)
    signer = session.get(Usuario, user_id)
    signature = WaybillSignature(user_id=user_id, role=party, name=_name(signer), rut=signer.national_id,
                                 signed_at=utc_now()).model_dump(mode="json")
    if party == "customer":
        record.customer_signature = signature
    else:
        record.provider_signature = signature
    updated = _view(session, service, party, record)
    session.commit()
    return updated


def require_waybill_signatures(session: Session, service_id: UUID) -> None:
    if waybill_exempt(session, service_id):
        return
    form = session.execute(
        select(FormularioServicio.estimated_weight, FormularioServicio.package_count)
        .join(Servicio, Servicio.form_id == FormularioServicio.id)
        .where(Servicio.id == service_id)
    ).one()
    if not form.estimated_weight or form.package_count is None:
        return  # Legacy services remain startable.
    record = session.get(ServiceWaybill, service_id)
    if record is None or not record.customer_signature or not record.provider_signature:
        raise HTTPException(409, "Falta firmar la carta de porte.")
