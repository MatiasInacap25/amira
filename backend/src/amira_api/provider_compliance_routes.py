"""Provider contract acceptance and insurance policies, both owner-only like the tax and payout data routes.

The owner (company owner or independent driver) accepts the current mandate contract and uploads insurance policies,
which an administrator reviews. Both gate publishing (see ``provider_profile_routes._missing_items``). Policy PDFs live
in the private ``INSURANCE_POLICIES_BUCKET`` and are only ever read through short-lived signed URLs.
"""

import logging
from collections.abc import Callable
from datetime import date
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from amira_api.account_routes import ClientRequestInfo, get_client_request_info
from amira_api.auth import AuthenticatedUser, get_current_user
from amira_api.clock import as_utc, utc_now
from amira_api.db import get_db_session
from amira_api.evidence_storage import EvidenceStorage, EvidenceStorageError, _supabase_storage, read_capped
from amira_api.invitation_routes import _owned_provider
from amira_api.models import AceptacionContrato, Perfil, PolizaSeguro
from amira_api.provider_compliance_schemas import (
    ContractAcceptance,
    ContractView,
    CoverageType,
    InsurancePolicyList,
    InsurancePolicyView,
    PolicyPdfUrl,
)
from amira_api.provider_contract import accepted_acceptance, current_contract
from amira_api.provider_insurance import chile_today, days_until_expiry, policy_counts
from amira_api.settings import Settings, get_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/provider/profile", tags=["provider-compliance"])
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]
ClientInfo = Annotated[ClientRequestInfo, Depends(get_client_request_info)]

STALE_VERSION_MESSAGE = "El contrato cambió. Recarga la página y vuelve a leerlo antes de aceptarlo."
PDF_TYPE_MESSAGE = "La póliza debe ser un archivo PDF."
PDF_SIZE_MESSAGE = "El PDF de la póliza es más grande que el tamaño permitido."
PDF_STORAGE_MESSAGE = "No pudimos guardar la póliza. Inténtalo nuevamente."
PDF_LINK_MESSAGE = "No pudimos crear el enlace de la póliza. Inténtalo nuevamente."
NOT_FOUND_MESSAGE = "Póliza no encontrada."
DATES_MESSAGE = "La vigencia hasta debe ser posterior a la vigencia desde."
TEXT_MESSAGE = "Completa la aseguradora y el número de póliza."


def _policy_storage(settings: Settings) -> EvidenceStorage:
    bucket = (settings.insurance_policies_bucket or "").strip()
    if not settings.supabase_url or settings.supabase_service_role_key is None or not bucket:
        raise HTTPException(status_code=503, detail="Insurance policy storage is not configured.")
    return _supabase_storage(settings.supabase_url, settings.supabase_service_role_key.get_secret_value(), bucket)


def get_insurance_policy_storage_resolver(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Callable[[], EvidenceStorage]:
    """Deferred so ownership and payload checks run before an unconfigured deployment answers 503."""
    return lambda: _policy_storage(settings)


ResolveStorage = Annotated[Callable[[], EvidenceStorage], Depends(get_insurance_policy_storage_resolver)]


def _contract_view(acceptance: AceptacionContrato | None) -> ContractView:
    contract = current_contract()
    return ContractView(
        version=contract.version, title=contract.title, body=contract.body, notice=contract.notice,
        accepted=acceptance is not None,
        accepted_at=as_utc(acceptance.accepted_at) if acceptance is not None else None,
    )


def _policy_view(policy: PolizaSeguro, today: date) -> InsurancePolicyView:
    return InsurancePolicyView(
        id=policy.id, insurer=policy.insurer, policy_number=policy.policy_number, coverage_type=policy.coverage_type,
        insured_amount=policy.insured_amount, valid_from=policy.valid_from, valid_to=policy.valid_to,
        status=policy.status, rejection_reason=policy.rejection_reason, expired=policy.valid_to < today,
        counts=policy_counts(policy, today), created_at=as_utc(policy.created_at),
    )


@router.get("/contract", response_model=ContractView)
def get_contract(current_user: CurrentUser, session: Database) -> ContractView:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    return _contract_view(accepted_acceptance(session, profile.id))


@router.post("/contract/accept", response_model=ContractView)
def accept_contract(
    payload: ContractAcceptance, current_user: CurrentUser, session: Database, client: ClientInfo,
) -> ContractView:
    user, profile, _, _ = _owned_provider(session, current_user.id, lock=True)
    if payload.version != current_contract().version:
        raise HTTPException(status_code=409, detail=STALE_VERSION_MESSAGE)
    existing = accepted_acceptance(session, profile.id)
    if existing is not None:
        return _contract_view(existing)
    acceptance = AceptacionContrato(
        id=uuid4(), profile_id=profile.id, accepted_by_user_id=user.id, contract_version=payload.version,
        accepted_at=utc_now(), ip=client.ip, user_agent=client.user_agent,
    )
    session.add(acceptance)
    try:
        session.commit()
    except IntegrityError:
        # A concurrent acceptance of the same version won; the unique index keeps one row.
        session.rollback()
        existing = accepted_acceptance(session, profile.id)
        if existing is None:
            raise
        return _contract_view(existing)
    return _contract_view(acceptance)


@router.get("/insurance-policies", response_model=InsurancePolicyList)
def list_insurance_policies(current_user: CurrentUser, session: Database) -> InsurancePolicyList:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    today = chile_today()
    rows = session.execute(
        select(PolizaSeguro).where(PolizaSeguro.profile_id == profile.id)
        .order_by(PolizaSeguro.created_at.desc(), PolizaSeguro.id)
    ).scalars().all()
    return InsurancePolicyList(
        policies=[_policy_view(row, today) for row in rows],
        expires_in_days=days_until_expiry(session, profile.id),
    )


def _discard_pdf(storage: EvidenceStorage, key: str) -> None:
    try:
        storage.delete(key)
    except EvidenceStorageError:
        logger.warning("Could not delete the unreferenced insurance policy PDF %s.", key, exc_info=True)


@router.post("/insurance-policies", response_model=InsurancePolicyView, status_code=201)
def create_insurance_policy(
    current_user: CurrentUser,
    session: Database,
    resolve_storage: ResolveStorage,
    settings: AppSettings,
    insurer: Annotated[str, Form(max_length=120)],
    policy_number: Annotated[str, Form(max_length=60)],
    coverage_type: Annotated[CoverageType, Form()],
    insured_amount: Annotated[int, Form(gt=0, le=10**13)],
    valid_from: Annotated[date, Form()],
    valid_to: Annotated[date, Form()],
    pdf: Annotated[UploadFile, File()],
) -> InsurancePolicyView:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    profile_id = profile.id
    insurer, policy_number = insurer.strip(), policy_number.strip()
    if not insurer or not policy_number:
        raise HTTPException(status_code=422, detail=TEXT_MESSAGE)
    if valid_to <= valid_from:
        raise HTTPException(status_code=422, detail=DATES_MESSAGE)

    storage = resolve_storage()
    data = read_capped(pdf, settings.insurance_policy_max_bytes)
    if data is None:
        raise HTTPException(status_code=413, detail=PDF_SIZE_MESSAGE)
    # The declared content type and filename are never trusted: a PDF starts with its magic bytes.
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail=PDF_TYPE_MESSAGE)

    # No transaction stays open while the object is in storage. The key is server-generated.
    session.rollback()
    policy_id = uuid4()
    key = f"insurance-policies/{profile_id}/{policy_id}.pdf"
    try:
        storage.upload(key, data, "application/pdf")
    except EvidenceStorageError as error:
        raise HTTPException(status_code=502, detail=PDF_STORAGE_MESSAGE) from error

    policy = PolizaSeguro(
        id=policy_id, profile_id=profile_id, insurer=insurer, policy_number=policy_number,
        coverage_type=coverage_type, insured_amount=insured_amount, valid_from=valid_from, valid_to=valid_to,
        pdf_storage_key=key, status="pending", created_at=utc_now(),
    )
    try:
        session.add(policy)
        session.commit()
    except Exception:
        session.rollback()
        _discard_pdf(storage, key)
        raise
    return _policy_view(policy, chile_today())


@router.get("/insurance-policies/{policy_id}/pdf-url", response_model=PolicyPdfUrl)
def get_insurance_policy_pdf_url(
    policy_id: UUID, current_user: CurrentUser, session: Database, resolve_storage: ResolveStorage, settings: AppSettings,
) -> PolicyPdfUrl:
    _, profile, _, _ = _owned_provider(session, current_user.id)
    policy = session.execute(
        select(PolizaSeguro).where(PolizaSeguro.id == policy_id, PolizaSeguro.profile_id == profile.id)
    ).scalar_one_or_none()
    if policy is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE)
    ttl = settings.insurance_policy_url_ttl_seconds
    try:
        url = resolve_storage().create_signed_url(policy.pdf_storage_key, ttl)
    except EvidenceStorageError as error:
        raise HTTPException(status_code=502, detail=PDF_LINK_MESSAGE) from error
    return PolicyPdfUrl(url=url, expires_in=ttl)
