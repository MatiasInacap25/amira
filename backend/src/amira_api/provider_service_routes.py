"""Authenticated provider queries and actions over contracted services.

A provider viewer is either the owner of a provider ``Perfil`` (company owner or independent driver), who sees
every service of that profile, or a company-employed driver (``Conductor.employer_profile_id`` set) who does not
own a profile, who sees only services they are assigned to through ``Servicio_Asignacion``. Any other account
gets 403. A service the viewer cannot see answers 404, never 403.

Only the profile owner assigns drivers and vehicles. Assigned drivers and the owner can start a service.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import Response, APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import and_, delete, exists, or_, select, update
from sqlalchemy.orm import Session

from amira_api.auth import AuthenticatedUser, get_current_user
from amira_api.clock import as_utc, utc_now
from amira_api.db import get_db_session
from amira_api.driver_verification import verified_driver_condition
from amira_api.evidence_storage import (
    EvidenceStorage,
    EvidenceStorageError,
    detect_photo_type,
    get_evidence_storage_resolver,
    read_capped,
)
from amira_api.moderation import require_enabled_vehicles
from amira_api.models import Conductor, Perfil, Servicio, ServicioAsignacion, ServicioUbicacion, Usuario, Vehiculo
from amira_api.provider_service_schemas import (
    AssignmentDriverOption,
    AssignmentOptions,
    AssignmentVehicleOption,
    DeliveryPhotoUrl,
    SameDayConflict,
    SameDayConflictResponse,
    ServiceAssignmentsUpdate,
    ServiceDetail,
    ServiceLocation,
    ServiceLocationInput,
    ServicePage,
    ServiceStatus,
)
from amira_api.service_views import (
    DELIVERY_PHOTO_LINK_MESSAGE,
    load_assignments,
    service_count,
    service_rows,
    shape_detail,
    shape_list_item,
    signed_delivery_photo,
)
from amira_api.settings import Settings, get_settings
from amira_api.payment_routes import refund_provider_resolver
from amira_api.refund_service import ensure_no_unresolved_refund
from amira_api.service_cancellation import cancel_service
from amira_api.payout_settlement import settlement_for_service
from amira_api.payout_settlement_schemas import PayoutSettlementView
from amira_api.tax_document_schemas import TaxDocumentView
from amira_api.tax_document_service import BOLETA, COMMISSION_INVOICE, document_views

from amira_api.merchandise_document import MerchandiseDocumentUrl, require_merchandise_document, signed_merchandise_document
from amira_api.waybill import WaybillConsent, WaybillView, read_waybill, require_waybill_signatures, sign_waybill, visible_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/provider", tags=["provider-services"])
MAX_PAGE_SIZE = 50
MAX_OFFSET = 5000
SANTIAGO = ZoneInfo("America/Santiago")
OPEN_STATUSES = ("confirmed", "in_progress")
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db_session)]
# Resolves the storage port only when a handler needs it, so checks that come first (404, 403, 409) win over a 503.
ResolveStorage = Annotated[Callable[[], EvidenceStorage], Depends(get_evidence_storage_resolver)]
AppSettings = Annotated[Settings, Depends(get_settings)]
PHOTO_MAX_SIZE_MESSAGE = "The delivery photo is larger than the allowed size."
PHOTO_TYPE_MESSAGE = "The delivery photo must be a JPEG, PNG or WebP image."
PHOTO_STORAGE_MESSAGE = "The delivery photo could not be stored. Try again."


@dataclass(frozen=True)
class ProviderViewer:
    user_id: UUID
    owned_profile_id: UUID | None
    driver_id: UUID | None
    employer_profile_id: UUID | None

    @property
    def is_owner(self) -> bool:
        return self.owned_profile_id is not None

    def visibility(self) -> list:
        """SQL conditions selecting the services this viewer may see."""
        if self.is_owner:
            return [Servicio.profile_id == self.owned_profile_id]
        assigned = exists().where(
            ServicioAsignacion.service_id == Servicio.id,
            ServicioAsignacion.driver_id == self.driver_id,
        )
        return [Servicio.profile_id == self.employer_profile_id, assigned]


def _provider_viewer(session: Session, current_user: AuthenticatedUser) -> ProviderViewer:
    # The unique constraints on Usuario, Perfil.ID_user and Conductor.ID_user make this a single row. The ordering
    # keeps the choice deterministic if that ever stops holding: the independent owner's own driver row wins.
    account = session.execute(
        select(Usuario.id, Perfil.id, Conductor.id, Conductor.employer_profile_id)
        .outerjoin(Perfil, Perfil.owner_user_id == Usuario.id)
        .outerjoin(Conductor, Conductor.user_id == Usuario.id)
        .where(Usuario.auth_user_id == current_user.id)
        .order_by(Conductor.employer_profile_id.is_(None).desc(), Conductor.id)
        .limit(1)
    ).first()
    if account is None:
        raise HTTPException(status_code=403, detail="A provisioned provider account is required.")
    viewer = ProviderViewer(*account)
    if not viewer.is_owner and viewer.employer_profile_id is None:
        raise HTTPException(status_code=403, detail="Only provider accounts can access provider services.")
    return viewer


def _visible_detail(session: Session, viewer: ProviderViewer, service_id: UUID) -> ServiceDetail | None:
    row = session.execute(service_rows(Servicio.id == service_id, *viewer.visibility())).mappings().one_or_none()
    if row is None:
        return None
    assignments = load_assignments(session, service_id)
    return shape_detail(
        row,
        "provider",
        can_manage=viewer.is_owner,
        viewer_assigned=any(assignment.driver_id == viewer.driver_id for assignment in assignments),
        assignments=assignments,
    )


def _lock_visible_service(session: Session, viewer: ProviderViewer, service_id: UUID):
    """Lock the service row for the viewer; a service the viewer cannot see is a 404."""
    service = session.execute(
        select(Servicio.id, Servicio.status, Servicio.service_at)
        .where(Servicio.id == service_id, *viewer.visibility())
        .with_for_update()
    ).one_or_none()
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found.")
    return service


def _unprocessable(message: str, error_type: str, location: str) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail=[{"loc": ["body", location], "msg": message, "type": error_type}],
    )


def _assignable_driver_filter(viewer: ProviderViewer):
    """Drivers the owner may assign: employed by the owned profile, or the owner's own independent driver row.

    Shared by the assignment options and the assignment write, so the two cannot drift apart.
    """
    return or_(
        Conductor.employer_profile_id == viewer.owned_profile_id,
        and_(Conductor.employer_profile_id.is_(None), Conductor.user_id == viewer.user_id),
    )


def _assignable_vehicle_filter(profile_id: UUID):
    """Vehicles the owner may assign: the ones that belong to the owned profile."""
    return Vehiculo.profile_id == profile_id


def _ensure_drivers_belong(session: Session, viewer: ProviderViewer, driver_ids: list[UUID]) -> None:
    # Locks the requested driver rows in id order before the same-day check. Requests that name the same drivers
    # serialize here, and the fixed order keeps two requests from locking the rows in opposite orders.
    belonging = set(
        session.execute(
            select(Conductor.id)
            .where(Conductor.id.in_(driver_ids), _assignable_driver_filter(viewer))
            .order_by(Conductor.id)
            .with_for_update()
        ).scalars()
    )
    if belonging != set(driver_ids):
        raise _unprocessable("Every driver must belong to this provider profile.", "driver_not_in_profile", "assignments")


def _ensure_drivers_verified(session: Session, driver_ids: list[UUID]) -> None:
    unverified = session.execute(
        select(Conductor.id).where(Conductor.id.in_(driver_ids), ~verified_driver_condition(Conductor.user_id))
    ).first()
    if unverified is not None:
        raise _unprocessable("Every driver must have verified certificates.", "driver_not_verified", "assignments")


def _ensure_vehicles_belong(session: Session, profile_id: UUID, vehicle_ids: list[UUID]) -> None:
    belonging = set(
        session.execute(
            select(Vehiculo.id).where(Vehiculo.id.in_(vehicle_ids), _assignable_vehicle_filter(profile_id))
        ).scalars()
    )
    if belonging != set(vehicle_ids):
        raise _unprocessable("Every vehicle must belong to this provider profile.", "vehicle_not_in_profile", "assignments")


def _santiago_day_bounds(service_at: datetime) -> tuple[datetime, datetime]:
    """UTC bounds of the America/Santiago calendar day that contains ``service_at``."""
    day = as_utc(service_at).astimezone(SANTIAGO).date()
    start = datetime.combine(day, time.min, tzinfo=SANTIAGO)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=SANTIAGO)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _same_day_conflicts(
    session: Session, service_id: UUID, service_at: datetime | None, driver_ids: list[UUID]
) -> list[SameDayConflict]:
    if service_at is None:
        return []
    start, end = _santiago_day_bounds(service_at)
    rows = session.execute(
        select(ServicioAsignacion.driver_id, Servicio.id, Servicio.service_at)
        .join(Servicio, Servicio.id == ServicioAsignacion.service_id)
        .where(
            ServicioAsignacion.driver_id.in_(driver_ids),
            Servicio.id != service_id,
            Servicio.status.in_(OPEN_STATUSES),
            Servicio.service_at >= start,
            Servicio.service_at < end,
        )
        .order_by(Servicio.service_at, Servicio.id)
    ).all()
    return [SameDayConflict(driver_id=row[0], service_id=row[1], service_at=row[2]) for row in rows]


@router.get("/services", response_model=ServicePage)
def list_provider_services(
    current_user: CurrentUser,
    session: Database,
    status: ServiceStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> ServicePage:
    viewer = _provider_viewer(session, current_user)
    conditions = viewer.visibility()
    if status is not None:
        conditions.append(Servicio.status == status)
    total = session.execute(service_count(*conditions)).scalar_one()
    rows = session.execute(
        service_rows(*conditions)
        .order_by(Servicio.created_at.desc(), Servicio.id.desc())
        .limit(limit)
        .offset(offset)
    ).mappings().all()
    return ServicePage(
        items=[shape_list_item(row, "provider") for row in rows], total=total, limit=limit, offset=offset
    )


@router.get("/services/{service_id}/waybill", response_model=WaybillView)
def get_provider_waybill(service_id: UUID, current_user: CurrentUser, session: Database, response: Response) -> WaybillView:
    viewer = _provider_viewer(session, current_user)
    service = visible_service(session, service_id, *viewer.visibility())
    response.headers["Cache-Control"] = "no-store"
    return read_waybill(session, service, "provider")


@router.post("/services/{service_id}/waybill", response_model=WaybillView)
def sign_provider_waybill(
    service_id: UUID, consent: WaybillConsent, current_user: CurrentUser, session: Database, response: Response,
) -> WaybillView:
    viewer = _provider_viewer(session, current_user)
    service = visible_service(session, service_id, *viewer.visibility(), lock=True)
    response.headers["Cache-Control"] = "no-store"
    return sign_waybill(session, service, "provider", viewer.user_id, consent)


@router.get("/services/{service_id}/merchandise-document", response_model=MerchandiseDocumentUrl)
def get_provider_merchandise_document(
    service_id: UUID, current_user: CurrentUser, session: Database, resolve_storage: ResolveStorage,
    settings: AppSettings, response: Response,
) -> MerchandiseDocumentUrl:
    viewer = _provider_viewer(session, current_user)
    response.headers["Cache-Control"] = "no-store"
    return signed_merchandise_document(
        session, service_id, tuple(viewer.visibility()), resolve_storage, settings.merchandise_document_url_ttl_seconds,
    )


@router.get("/services/{service_id}/documents", response_model=list[TaxDocumentView])
def get_provider_service_documents(service_id: UUID, current_user: CurrentUser, session: Database) -> list[TaxDocumentView]:
    viewer = _provider_viewer(session, current_user)
    # A service the viewer cannot see is a 404; a visible service read by an employed driver is a 403 (money data).
    visible = session.execute(select(Servicio.id).where(Servicio.id == service_id, *viewer.visibility())).first()
    if visible is None:
        raise HTTPException(status_code=404, detail="Service not found.")
    if not viewer.is_owner:
        raise HTTPException(status_code=403, detail="Only the profile owner can read the documents of this service.")
    return document_views(session, service_id, (BOLETA, COMMISSION_INVOICE))


@router.get("/services/{service_id}/settlement", response_model=PayoutSettlementView)
def get_provider_service_settlement(service_id: UUID, current_user: CurrentUser, session: Database) -> PayoutSettlementView:
    viewer = _provider_viewer(session, current_user)
    # Same rule as the documents: invisible is 404, an employed driver is 403 (money data).
    visible = session.execute(select(Servicio.id).where(Servicio.id == service_id, *viewer.visibility())).first()
    if visible is None:
        raise HTTPException(status_code=404, detail="Service not found.")
    if not viewer.is_owner:
        raise HTTPException(status_code=403, detail="Only the profile owner can read the settlement of this service.")
    settlement = settlement_for_service(session, service_id)
    if settlement is None:
        raise HTTPException(status_code=404, detail="Aún no se libera el pago de este servicio.")
    return settlement


@router.get("/services/{service_id}", response_model=ServiceDetail)
def get_provider_service(service_id: UUID, current_user: CurrentUser, session: Database) -> ServiceDetail:
    viewer = _provider_viewer(session, current_user)
    detail = _visible_detail(session, viewer, service_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Service not found.")
    return detail


@router.get("/services/{service_id}/assignment-options", response_model=AssignmentOptions)
def get_service_assignment_options(service_id: UUID, current_user: CurrentUser, session: Database) -> AssignmentOptions:
    viewer = _provider_viewer(session, current_user)
    visible = session.execute(
        select(Servicio.id).where(Servicio.id == service_id, *viewer.visibility())
    ).one_or_none()
    if visible is None:
        raise HTTPException(status_code=404, detail="Service not found.")
    if not viewer.is_owner:
        raise HTTPException(status_code=403, detail="Only the profile owner can manage this service.")

    driver_rows = session.execute(
        select(
            Conductor.id, Usuario.first_name, Usuario.last_name, Conductor.employer_profile_id,
            verified_driver_condition(Conductor.user_id).label("verified"),
        )
        .join(Usuario, Usuario.id == Conductor.user_id)
        .where(_assignable_driver_filter(viewer))
    ).all()
    # A NULL employer can only match the owner's own independent row (see _assignable_driver_filter).
    drivers = [
        AssignmentDriverOption(
            driver_id=row[0], first_name=row[1], last_name=row[2], is_owner=row[3] is None, verified=bool(row[4])
        )
        for row in driver_rows
    ]

    vehicle_rows = session.execute(
        select(Vehiculo.id, Vehiculo.brand, Vehiculo.model, Vehiculo.plate)
        .where(_assignable_vehicle_filter(viewer.owned_profile_id), Vehiculo.disabled_at.is_(None))
    ).all()
    vehicles = [
        AssignmentVehicleOption(vehicle_id=row[0], vehicle_label=f"{row[1]} {row[2]}".strip(), plate=row[3])
        for row in vehicle_rows
    ]

    return AssignmentOptions(
        drivers=sorted(drivers, key=lambda driver: (driver.first_name, driver.last_name, str(driver.driver_id))),
        vehicles=sorted(vehicles, key=lambda vehicle: (vehicle.vehicle_label, vehicle.plate, str(vehicle.vehicle_id))),
    )


@router.put("/services/{service_id}/assignments", response_model=ServiceDetail)
def replace_service_assignments(
    service_id: UUID,
    payload: ServiceAssignmentsUpdate,
    current_user: CurrentUser,
    session: Database,
) -> ServiceDetail | JSONResponse:
    viewer = _provider_viewer(session, current_user)
    service = _lock_visible_service(session, viewer, service_id)
    if not viewer.is_owner:
        raise HTTPException(status_code=403, detail="Only the profile owner can manage this service.")
    if service.status != "confirmed":
        raise HTTPException(status_code=409, detail="Only confirmed services can be assigned.")

    driver_ids = [pair.driver_id for pair in payload.assignments]
    vehicle_ids = [pair.vehicle_id for pair in payload.assignments]
    _ensure_drivers_belong(session, viewer, driver_ids)
    _ensure_drivers_verified(session, driver_ids)
    _ensure_vehicles_belong(session, viewer.owned_profile_id, vehicle_ids)
    require_enabled_vehicles(session, vehicle_ids)

    if not payload.confirm_same_day_conflicts:
        conflicts = _same_day_conflicts(session, service_id, service.service_at, driver_ids)
        if conflicts:
            body = SameDayConflictResponse(
                detail="Some drivers already have a service on the same day.", conflicts=conflicts
            )
            return JSONResponse(status_code=409, content=body.model_dump(by_alias=True, mode="json"))

    session.execute(delete(ServicioAsignacion).where(ServicioAsignacion.service_id == service_id))
    session.add_all([
        ServicioAsignacion(
            id=uuid4(),
            service_id=service_id,
            driver_id=pair.driver_id,
            vehicle_id=pair.vehicle_id,
            assigned_by_user_id=viewer.user_id,
        )
        for pair in payload.assignments
    ])
    session.commit()
    return _visible_detail(session, viewer, service_id)


@router.post("/services/{service_id}/start", response_model=ServiceDetail)
def start_provider_service(
    service_id: UUID, current_user: CurrentUser, session: Database, location: ServiceLocationInput
) -> ServiceDetail:
    viewer = _provider_viewer(session, current_user)
    service = _lock_visible_service(session, viewer, service_id)
    if service.status != "confirmed":
        raise HTTPException(status_code=409, detail="Only confirmed services can be started.")
    ensure_no_unresolved_refund(session, service_id)
    has_assignment = session.execute(
        select(exists().where(ServicioAsignacion.service_id == service_id))
    ).scalar_one()
    if not has_assignment:
        raise HTTPException(status_code=409, detail="Assign at least one driver and vehicle before starting.")
    # Assignments made before drivers had to verify their certificates are caught here.
    unverified_assignment = session.execute(
        select(ServicioAsignacion.id)
        .join(Conductor, Conductor.id == ServicioAsignacion.driver_id)
        .where(ServicioAsignacion.service_id == service_id, ~verified_driver_condition(Conductor.user_id))
    ).first()
    if unverified_assignment is not None:
        raise HTTPException(status_code=409, detail="Every assigned driver must be verified before starting.")

    require_waybill_signatures(session, service_id)
    require_merchandise_document(session, service_id)

    # The status change and the first location share this transaction: a started service always has a position.
    now = utc_now()
    session.execute(
        update(Servicio)
        .where(Servicio.id == service_id)
        .values(status="in_progress", starts_at=now, started_by_user_id=viewer.user_id)
    )
    _store_location(session, service_id, location, now)
    session.commit()
    return _visible_detail(session, viewer, service_id)


def _store_location(session: Session, service_id: UUID, location: ServiceLocationInput, now: datetime) -> ServicioUbicacion:
    """Insert or update the single location row. The caller holds the service row lock, so this cannot race."""
    row = session.get(ServicioUbicacion, service_id)
    if row is None:
        row = ServicioUbicacion(service_id=service_id)
        session.add(row)
    row.latitude = Decimal(str(location.latitude))
    row.longitude = Decimal(str(location.longitude))
    row.accuracy_meters = None if location.accuracy is None else Decimal(str(location.accuracy))
    row.updated_at = now
    return row


def _location_view(row: ServicioUbicacion) -> ServiceLocation:
    return ServiceLocation(
        latitude=float(row.latitude),
        longitude=float(row.longitude),
        accuracy=None if row.accuracy_meters is None else float(row.accuracy_meters),
        updated_at=row.updated_at,
    )


@router.put("/services/{service_id}/location", response_model=ServiceLocation)
def update_provider_service_location(
    service_id: UUID, current_user: CurrentUser, session: Database, location: ServiceLocationInput
) -> ServiceLocation:
    viewer = _provider_viewer(session, current_user)
    service = _lock_visible_service(session, viewer, service_id)
    if not _is_assigned_driver(session, viewer, service_id):
        raise HTTPException(status_code=403, detail="Only an assigned driver can share the location of this service.")
    if service.status != "in_progress":
        raise HTTPException(status_code=409, detail="Only in-progress services can receive a location.")
    row = _store_location(session, service_id, location, utc_now())
    session.commit()
    return _location_view(row)


@router.get("/services/{service_id}/location", response_model=ServiceLocation)
def get_provider_service_location(service_id: UUID, current_user: CurrentUser, session: Database) -> ServiceLocation:
    viewer = _provider_viewer(session, current_user)
    # A service the viewer cannot see answers exactly like the service detail, before any location lookup.
    service = session.execute(
        select(Servicio.id, Servicio.status).where(Servicio.id == service_id, *viewer.visibility())
    ).one_or_none()
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found.")
    row = _current_location(session, service_id, service.status)
    if row is None:
        raise HTTPException(status_code=404, detail="Service location not found.")
    return _location_view(row)


def _current_location(session: Session, service_id: UUID, status: str) -> ServicioUbicacion | None:
    """The stored position, but only while the service is in progress; after completion there is none to show."""
    if status != "in_progress":
        return None
    return session.get(ServicioUbicacion, service_id)


def _is_assigned_driver(session: Session, viewer: ProviderViewer, service_id: UUID) -> bool:
    if viewer.driver_id is None:
        return False
    return session.execute(
        select(
            exists().where(
                ServicioAsignacion.service_id == service_id,
                ServicioAsignacion.driver_id == viewer.driver_id,
            )
        )
    ).scalar_one()


@router.post("/services/{service_id}/complete", response_model=ServiceDetail)
def complete_provider_service(
    service_id: UUID,
    current_user: CurrentUser,
    session: Database,
    resolve_storage: ResolveStorage,
    settings: AppSettings,
    photo: Annotated[UploadFile, File()],
) -> ServiceDetail:
    viewer = _provider_viewer(session, current_user)
    service = _lock_visible_service(session, viewer, service_id)
    if not _is_assigned_driver(session, viewer, service_id):
        raise HTTPException(status_code=403, detail="Only an assigned driver can complete this service.")
    if service.status != "in_progress":
        raise HTTPException(status_code=409, detail="Only in-progress services can be completed.")
    # The row lock is released before the photo is read and uploaded, so a slow upload never blocks other writers.
    session.rollback()

    storage = resolve_storage()
    content = read_capped(photo, settings.service_evidence_max_bytes)
    if content is None:
        raise HTTPException(status_code=413, detail=PHOTO_MAX_SIZE_MESSAGE)
    photo_type = detect_photo_type(content[:12])
    if photo_type is None:
        raise HTTPException(status_code=415, detail=PHOTO_TYPE_MESSAGE)

    # The upload happens before any write: if it fails, nothing is recorded and the service stays in progress.
    key = f"services/{service_id}/{uuid4()}.{photo_type.extension}"
    try:
        storage.upload(key, content, photo_type.content_type)
    except EvidenceStorageError as error:
        raise HTTPException(status_code=502, detail=PHOTO_STORAGE_MESSAGE) from error

    try:
        _record_completion(session, viewer, service_id, key, settings)
    except Exception:
        # The photo is not referenced by any service, so it is removed. Nothing else is written on this path.
        session.rollback()
        _discard_photo(storage, key)
        raise
    return _visible_detail(session, viewer, service_id)


def _record_completion(
    session: Session, viewer: ProviderViewer, service_id: UUID, key: str, settings: Settings
) -> None:
    """Lock the service again, re-check that it is still in progress, then write the completion."""
    service = _lock_visible_service(session, viewer, service_id)
    if service.status != "in_progress":
        raise HTTPException(status_code=409, detail="Only in-progress services can be completed.")
    now = utc_now()
    session.execute(
        update(Servicio)
        .where(Servicio.id == service_id)
        .values(
            status="completed",
            delivery_evidence_key=key,
            completed_at=now,
            completion_notified_at=now,
            payout_deadline_at=now + timedelta(hours=settings.service_claim_window_hours),
        )
    )
    # The live position is only useful while the service is in progress, so it is removed in the same transaction.
    session.execute(delete(ServicioUbicacion).where(ServicioUbicacion.service_id == service_id))
    session.commit()


def _discard_photo(storage: EvidenceStorage, key: str) -> None:
    """Best effort: a failed delete leaves a stored but unreferenced photo, so it is logged and never raised."""
    try:
        storage.delete(key)
    except EvidenceStorageError:
        logger.warning("Could not delete the unreferenced delivery photo %s.", key, exc_info=True)


@router.get("/services/{service_id}/delivery-photo", response_model=DeliveryPhotoUrl)
def get_provider_delivery_photo(
    service_id: UUID,
    current_user: CurrentUser,
    session: Database,
    resolve_storage: ResolveStorage,
    settings: AppSettings,
) -> DeliveryPhotoUrl:
    viewer = _provider_viewer(session, current_user)
    row = session.execute(
        select(Servicio.delivery_evidence_key).where(Servicio.id == service_id, *viewer.visibility())
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Service not found.")
    if row[0] is None:
        raise HTTPException(status_code=404, detail="Delivery photo not found.")
    # Storage is resolved only now, so a viewer who cannot see the photo gets 404 even when storage is unconfigured.
    storage = resolve_storage()
    try:
        return signed_delivery_photo(storage, row[0], settings.service_evidence_url_ttl_seconds)
    except EvidenceStorageError as error:
        raise HTTPException(status_code=502, detail=DELIVERY_PHOTO_LINK_MESSAGE) from error


@router.post("/services/{service_id}/cancel", response_model=ServiceDetail)
def cancel_provider_service(service_id: UUID, current_user: CurrentUser, session: Database, settings: AppSettings) -> ServiceDetail:
    viewer = _provider_viewer(session, current_user)
    _lock_visible_service(session, viewer, service_id)
    if not viewer.is_owner:
        raise HTTPException(status_code=403, detail="Only the profile owner can manage this service.")
    cancel_service(session, service_id, "provider", resolve_provider=refund_provider_resolver(settings))
    session.commit()
    return _visible_detail(session, viewer, service_id)
