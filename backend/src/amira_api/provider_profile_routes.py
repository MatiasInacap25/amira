"""Provider profile settings: read, edit, and publish or unpublish the caller's own provider profile.

Only the owner of a provider ``Perfil`` may use these routes (see ``invitation_routes._owned_provider``). Every other
account gets 403. Publishing makes the profile visible in public provider search; unpublishing hides it again.
"""

import logging
from typing import Annotated
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, File, HTTPException, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from amira_api.auth import AuthenticatedUser, get_current_user
from amira_api.clock import as_utc, utc_now
from amira_api.db import get_db_session
from amira_api.driver_verification import is_driver_verified
from amira_api.evidence_storage import EvidenceStorage, EvidenceStorageError, PhotoType, TaxEvidenceStorage, detect_photo_type, read_capped
from amira_api.invitation_routes import _owned_provider
from amira_api.provider_contract import accepted_acceptance
from amira_api.provider_insurance import has_counting_policy
from amira_api.moderation import require_unsuspended_provider
from amira_api.models import Commune, Perfil, ServicioDisponible, TipoServicio
from amira_api.provider_payout_account import payout_account_view, save_payout_account
from amira_api.provider_profile_schemas import (
    PAYOUT_FIELD_MESSAGES,
    TAX_FIELD_MESSAGES,
    ProviderPayoutAccountUpdate,
    ProviderPayoutAccountView,
    ProviderProfileUpdate,
    ProviderProfileView,
    ProviderTaxDataUpdate,
    ProviderTaxDataView,
    TaxEvidenceUrl,
)
from amira_api.provider_tax import provider_tax_identity
from amira_api.service_type_visibility import hidden_service_type_clause, visible_service_type_clause
from amira_api.settings import Settings, get_settings

logger = logging.getLogger(__name__)
AppSettings = Annotated[Settings, Depends(get_settings)]

router = APIRouter(prefix="/api/provider/profile", tags=["provider-profile"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db_session)]
SANTIAGO = ZoneInfo("America/Santiago")
CERTIFICATE_REQUIRED = "Debes subir el certificado de inicio de actividades."


def _missing_items(
    session: Session, profile: Perfil, service_type_ids: list[UUID], *, require_tax_verification: bool = True,
    require_compliance: bool = True,
) -> list[str]:
    missing: list[str] = []
    if not (profile.description or "").strip():
        missing.append("description")
    if profile.commune_code is None:
        missing.append("commune")
    if not service_type_ids:
        missing.append("service_types")
    # An independent driver is the one who drives, so their certificates must be verified before they are listed.
    if profile.kind == "independent_driver" and not is_driver_verified(session, profile.owner_user_id):
        missing.append("driver_verification")
    if require_tax_verification:
        if profile.tax_status != "verified" or not profile.activity_certificate_key:
            missing.append("tax_verification")
        if profile.tax_status == "verified" and not profile.boleta_enabled_declared:
            missing.append("boleta_enablement")
    # Contract and insurance gate new publication only; a published profile is never unpublished when they lapse.
    if require_compliance and accepted_acceptance(session, profile.id) is None:
        missing.append("contract")
    if require_compliance and not has_counting_policy(session, profile.id):
        missing.append("insurance")
    return missing


def _profile_view(session: Session, profile: Perfil) -> ProviderProfileView:
    service_type_ids = list(session.execute(
        select(ServicioDisponible.service_type_id)
        .where(ServicioDisponible.profile_id == profile.id)
        .order_by(ServicioDisponible.service_type_id)
    ).scalars())
    return ProviderProfileView(
        name=profile.name,
        kind=profile.kind,
        description=profile.description,
        commune_code=profile.commune_code,
        service_type_ids=service_type_ids,
        published=profile.public_activated_at is not None,
        missing=_missing_items(session, profile, service_type_ids),
    )


@router.get("", response_model=ProviderProfileView)
def get_provider_profile(current_user: CurrentUser, session: Database) -> ProviderProfileView:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    return _profile_view(session, profile)


def tax_data_view(profile: Perfil) -> ProviderTaxDataView:
    legal_name, tax_id = provider_tax_identity(profile)
    return ProviderTaxDataView(
        legal_name=legal_name,
        tax_id=tax_id,
        activity_code=profile.activity_code,
        activity_description=profile.activity_description,
        tax_address=profile.tax_address,
        tax_commune_code=profile.tax_commune_code,
        activity_start_date=profile.activity_start_date,
        declares_active_activities=profile.activity_start_date is not None,
        boleta_enabled_declared=profile.boleta_enabled_declared,
        boleta_enabled_declared_at=(
            as_utc(profile.boleta_enabled_declared_at) if profile.boleta_enabled_declared_at is not None else None
        ),
        has_activity_certificate=profile.activity_certificate_key is not None,
        activity_certificate_uploaded_at=(
            as_utc(profile.activity_certificate_uploaded_at) if profile.activity_certificate_uploaded_at else None
        ),
        has_evidence=profile.tax_evidence_key is not None,
        evidence_uploaded_at=(
            as_utc(profile.tax_evidence_uploaded_at) if profile.tax_evidence_uploaded_at is not None else None
        ),
        status=profile.tax_status,
        rejection_reason=profile.tax_rejection_reason,
        reviewed_at=as_utc(profile.tax_reviewed_at) if profile.tax_reviewed_at is not None else None,
    )


@router.get("/tax-data", response_model=ProviderTaxDataView)
def get_provider_tax_data(current_user: CurrentUser, session: Database) -> ProviderTaxDataView:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    return tax_data_view(profile)


def _tax_error(loc: tuple, message: str) -> dict:
    return {"loc": ["body", *loc], "msg": message, "type": "value_error"}


@router.put(
    "/tax-data",
    response_model=ProviderTaxDataView,
    openapi_extra={"requestBody": {"content": {"application/json": {"schema": ProviderTaxDataUpdate.model_json_schema()}}}},
)
def update_provider_tax_data(
    payload: Annotated[object, Body()], current_user: CurrentUser, session: Database,
) -> ProviderTaxDataView:
    _, profile, _, _ = _owned_provider(session, current_user.id, lock=True)
    # Translate locally without returning Pydantic's original input (which contains tax data).
    if profile.kind != "company" and isinstance(payload, dict) and "legal_name" in payload:
        raise HTTPException(422, detail=[_tax_error(("legal_name",), "La razón social solo corresponde a empresas.")])
    try:
        update = ProviderTaxDataUpdate.model_validate(payload)
    except ValidationError as exc:
        detail = [
            _tax_error(error["loc"], TAX_FIELD_MESSAGES.get(
                error["loc"][0] if error["loc"] else "", "El campo no es válido.",
            ))
            for error in exc.errors(include_input=False)
        ]
        raise HTTPException(422, detail=detail) from None

    detail = []
    if profile.kind == "company" and update.legal_name is None:
        detail.append(_tax_error(("legal_name",), TAX_FIELD_MESSAGES["legal_name"]))
    if update.activity_start_date > utc_now().astimezone(SANTIAGO).date():
        detail.append(_tax_error(("activity_start_date",), TAX_FIELD_MESSAGES["activity_start_date"]))
    if session.get(Commune, update.tax_commune_code) is None:
        detail.append(_tax_error(("tax_commune_code",), TAX_FIELD_MESSAGES["tax_commune_code"]))
    if not profile.activity_certificate_key:
        detail.append(_tax_error(("activity_certificate",), CERTIFICATE_REQUIRED))
    if detail:
        raise HTTPException(422, detail=detail)

    profile.legal_name = update.legal_name
    profile.activity_code = update.activity_code
    profile.activity_description = update.activity_description
    profile.tax_address = update.tax_address
    profile.tax_commune_code = update.tax_commune_code
    profile.activity_start_date = update.activity_start_date
    if not profile.boleta_enabled_declared:
        profile.boleta_enabled_declared = update.boleta_enabled_declared
        profile.boleta_enabled_declared_at = utc_now()
    _return_tax_data_to_review(profile)
    response = tax_data_view(profile)
    session.commit()
    return response


def _return_tax_data_to_review(profile: Perfil) -> None:
    profile.tax_status = "pending"
    profile.tax_rejection_reason = None
    profile.tax_reviewed_at = None


def _discard_tax_evidence(storage: EvidenceStorage, key: str | None) -> None:
    if key is None:
        return
    try:
        storage.delete(key)
    except EvidenceStorageError:
        logger.warning("Could not delete unreferenced tax evidence.", exc_info=True)


def _has_submitted_tax_data(profile: Perfil) -> bool:
    return profile.tax_status is not None and profile.boleta_enabled_declared


def _require_submitted_tax_data(profile: Perfil) -> None:
    if not _has_submitted_tax_data(profile):
        raise HTTPException(409, "Guarda la declaración de boleta electrónica antes de adjuntar un comprobante.")


@router.post("/tax-data/evidence", response_model=ProviderTaxDataView, status_code=201)
def upload_tax_evidence(
    current_user: CurrentUser, session: Database, resolve_storage: TaxEvidenceStorage, settings: AppSettings,
    file: Annotated[UploadFile, File()],
) -> ProviderTaxDataView:
    return _upload_tax_attachment(current_user, session, resolve_storage, settings, file, certificate=False)


@router.post("/tax-data/activity-certificate", response_model=ProviderTaxDataView, status_code=201)
def upload_activity_certificate(
    current_user: CurrentUser, session: Database, resolve_storage: TaxEvidenceStorage, settings: AppSettings,
    file: Annotated[UploadFile, File()],
) -> ProviderTaxDataView:
    return _upload_tax_attachment(current_user, session, resolve_storage, settings, file, certificate=True)


def _upload_tax_attachment(
    current_user: CurrentUser, session: Database, resolve_storage: TaxEvidenceStorage, settings: AppSettings,
    file: UploadFile, *, certificate: bool,
) -> ProviderTaxDataView:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    profile_id = profile.id
    storage = resolve_storage()
    if not certificate:
        _require_submitted_tax_data(profile)
    label = "certificado" if certificate else "comprobante"
    limit = settings.activity_certificate_max_bytes if certificate else settings.tax_evidence_max_bytes
    data = read_capped(file, limit)
    if data is None:
        raise HTTPException(413, f"El {label} supera el tamaño permitido.")
    file_type = PhotoType("application/pdf", "pdf") if data.startswith(b"%PDF-") else detect_photo_type(data[:12])
    if file_type is None:
        raise HTTPException(415, f"El {label} debe ser un archivo PDF, JPEG, PNG o WebP.")

    # Put the object first without holding the profile row lock during network I/O.
    session.rollback()
    prefix = "activity-certificates" if certificate else "tax-evidence"
    key = f"{prefix}/{profile_id}/{uuid4()}.{file_type.extension}"
    try:
        storage.upload(key, data, file_type.content_type)
    except EvidenceStorageError as error:
        raise HTTPException(502, f"No pudimos guardar el {label}. Inténtalo nuevamente.") from error

    try:
        _, profile, _, _ = _owned_provider(session, current_user.id, lock=True)
        if profile.id != profile_id:
            raise HTTPException(409, "El perfil cambió. Vuelve a intentar la carga.")
        if certificate:
            previous_key = profile.activity_certificate_key
            profile.activity_certificate_key = key
            profile.activity_certificate_uploaded_at = utc_now()
        else:
            _require_submitted_tax_data(profile)
            previous_key = profile.tax_evidence_key
            profile.tax_evidence_key = key
            profile.tax_evidence_uploaded_at = utc_now()
        if _has_submitted_tax_data(profile):
            _return_tax_data_to_review(profile)
        updated = tax_data_view(profile)
        session.flush()
    except Exception:
        session.rollback()
        _discard_tax_evidence(storage, key)
        raise

    try:
        session.commit()
    except Exception:
        # A lost commit acknowledgement can mean either key is still referenced.
        logger.warning("Tax evidence commit outcome is unknown; leaving both objects in storage.")
        session.rollback()
        raise

    _discard_tax_evidence(storage, previous_key)
    return updated


@router.get("/tax-data/evidence/url", response_model=TaxEvidenceUrl)
def get_tax_evidence_url(
    current_user: CurrentUser, session: Database, resolve_storage: TaxEvidenceStorage, settings: AppSettings,
    response: Response,
) -> TaxEvidenceUrl:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    key = profile.tax_evidence_key
    if key is None:
        raise HTTPException(404, "No se encontró el comprobante.")
    ttl = settings.tax_evidence_url_ttl_seconds
    try:
        url = resolve_storage().create_signed_url(key, ttl)
    except EvidenceStorageError as error:
        raise HTTPException(502, "No pudimos crear el enlace del comprobante. Inténtalo nuevamente.") from error
    response.headers["Cache-Control"] = "no-store"
    return TaxEvidenceUrl(url=url, expires_in=ttl, kind="pdf" if key.endswith(".pdf") else "image")


@router.get("/tax-data/activity-certificate/url", response_model=TaxEvidenceUrl)
def get_activity_certificate_url(
    current_user: CurrentUser, session: Database, resolve_storage: TaxEvidenceStorage, settings: AppSettings,
    response: Response,
) -> TaxEvidenceUrl:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    key = profile.activity_certificate_key
    if not key:
        raise HTTPException(404, "No se encontró el certificado.")
    ttl = settings.tax_evidence_url_ttl_seconds
    try:
        url = resolve_storage().create_signed_url(key, ttl)
    except EvidenceStorageError as error:
        raise HTTPException(502, "No pudimos crear el enlace del certificado. Inténtalo nuevamente.") from error
    response.headers["Cache-Control"] = "no-store"
    return TaxEvidenceUrl(url=url, expires_in=ttl, kind="pdf" if key.endswith(".pdf") else "image")


@router.delete("/tax-data/evidence", response_model=ProviderTaxDataView)
def delete_tax_evidence(
    current_user: CurrentUser, session: Database, resolve_storage: TaxEvidenceStorage,
) -> ProviderTaxDataView:
    _, profile, _, _ = _owned_provider(session, current_user.id, lock=True)
    key = profile.tax_evidence_key
    if key is None:
        raise HTTPException(404, "No se encontró el comprobante.")
    storage = resolve_storage()
    profile.tax_evidence_key = None
    profile.tax_evidence_uploaded_at = None
    _return_tax_data_to_review(profile)
    updated = tax_data_view(profile)
    session.commit()
    _discard_tax_evidence(storage, key)
    return updated


@router.get("/payout-account", response_model=ProviderPayoutAccountView)
def get_provider_payout_account(current_user: CurrentUser, session: Database) -> ProviderPayoutAccountView:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    return payout_account_view(session, profile)


@router.put(
    "/payout-account",
    response_model=ProviderPayoutAccountView,
    openapi_extra={"requestBody": {"content": {"application/json": {"schema": ProviderPayoutAccountUpdate.model_json_schema()}}}},
)
def update_provider_payout_account(
    payload: Annotated[object, Body()], current_user: CurrentUser, session: Database,
) -> ProviderPayoutAccountView:
    _, profile, _, _ = _owned_provider(session, current_user.id, lock=True)
    # Translate locally: Pydantic's original input would echo the bank account data back.
    try:
        update = ProviderPayoutAccountUpdate.model_validate(payload)
    except ValidationError as exc:
        detail = [
            _tax_error(error["loc"], PAYOUT_FIELD_MESSAGES.get(
                error["loc"][0] if error["loc"] else "", "El campo no es válido.",
            ))
            for error in exc.errors(include_input=False)
        ]
        raise HTTPException(422, detail=detail) from None
    save_payout_account(session, profile, update)
    response = payout_account_view(session, profile)
    session.commit()
    return response


@router.put("", response_model=ProviderProfileView)
def update_provider_profile(
    payload: ProviderProfileUpdate,
    current_user: CurrentUser,
    session: Database,
) -> ProviderProfileView:
    _, profile, _, _ = _owned_provider(session, current_user.id, lock=True)

    if payload.name is not None and profile.kind != "company":
        raise HTTPException(status_code=422, detail="Only company profiles have a name.")
    # name is optional in the schema because independent drivers never send it; a company must send a real name,
    # so both an omitted key and an explicit null are rejected before anything is written.
    if profile.kind == "company" and payload.name is None:
        raise HTTPException(status_code=422, detail="Company profiles require a name.")
    if payload.commune_code is not None and session.get(Commune, payload.commune_code) is None:
        raise HTTPException(status_code=422, detail="Unknown commune.")

    service_type_ids = list(dict.fromkeys(payload.service_type_ids))
    # A hidden type the profile already has is kept: the form does not offer it, so a save that omits it must not drop
    # the link, and sending it back is allowed. Newly selecting a hidden type is refused like an unknown type.
    kept_hidden_ids = list(session.execute(
        select(TipoServicio.id)
        .join(ServicioDisponible, ServicioDisponible.service_type_id == TipoServicio.id)
        .where(ServicioDisponible.profile_id == profile.id, hidden_service_type_clause())
    ).scalars())
    if service_type_ids:
        known = set(session.execute(
            select(TipoServicio.id).where(
                TipoServicio.id.in_(service_type_ids),
                or_(visible_service_type_clause(), TipoServicio.id.in_(kept_hidden_ids)),
            )
        ).scalars())
        if known != set(service_type_ids):
            raise HTTPException(status_code=422, detail="Unknown service type.")
    service_type_ids += [service_type_id for service_type_id in kept_hidden_ids if service_type_id not in service_type_ids]

    if payload.name is not None:
        profile.name = payload.name
    profile.description = payload.description
    profile.commune_code = payload.commune_code
    session.execute(delete(ServicioDisponible).where(ServicioDisponible.profile_id == profile.id))
    session.add_all(
        ServicioDisponible(id=uuid4(), profile_id=profile.id, service_type_id=service_type_id)
        for service_type_id in service_type_ids
    )
    # Tax review gates new publication, not the continued visibility of already published providers.
    if profile.public_activated_at is not None and _missing_items(
        session, profile, service_type_ids, require_tax_verification=False, require_compliance=False,
    ):
        profile.public_activated_at = None
    session.commit()
    return _profile_view(session, profile)


@router.post("/publish", response_model=ProviderProfileView)
def publish_provider_profile(current_user: CurrentUser, session: Database) -> ProviderProfileView:
    _, profile, _, _ = _owned_provider(session, current_user.id, lock=True)
    require_unsuspended_provider(session, profile.id)
    service_type_ids = list(session.execute(
        select(ServicioDisponible.service_type_id).where(ServicioDisponible.profile_id == profile.id)
    ).scalars())
    missing = _missing_items(session, profile, service_type_ids)
    if missing:
        raise HTTPException(status_code=422, detail={"message": "Profile is incomplete.", "missing": missing})

    if profile.public_activated_at is None:
        profile.public_activated_at = utc_now()
    session.commit()
    return _profile_view(session, profile)


@router.post("/unpublish", response_model=ProviderProfileView)
def unpublish_provider_profile(current_user: CurrentUser, session: Database) -> ProviderProfileView:
    _, profile, _, _ = _owned_provider(session, current_user.id, lock=True)
    profile.public_activated_at = None
    session.commit()
    return _profile_view(session, profile)
