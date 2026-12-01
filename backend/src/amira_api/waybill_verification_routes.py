"""Unauthenticated verification of a frozen waybill by its random token; exposes the minimum an inspector needs."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.db import get_db_session
from amira_api.models import Commune, Servicio, ServiceWaybill, Usuario
from amira_api.public_schemas import PublicResponse
from amira_api.waybill import Party, WaybillContent, short_code, snapshot_hash

router = APIRouter(prefix="/api/public", tags=["public waybill verification"])
Database = Annotated[Session, Depends(get_db_session)]
MAX_TOKEN_LENGTH = 128


class PublicWaybillSignature(PublicResponse):
    role: Party
    name: str  # First name and last-name initial only.
    signed_at: datetime


class PublicWaybillVerification(PublicResponse):
    number: str
    issued_at: datetime
    status: str
    signatures: list[PublicWaybillSignature]
    origin_commune: str | None
    destination_commune: str | None
    verification_code: str
    verification_hash: str
    unmodified: bool
    message: str


def _masked(session: Session, signature: dict) -> str:
    signer = session.get(Usuario, UUID(signature["user_id"]))
    first, last = (signer.first_name, signer.last_name) if signer else (signature["name"], "")
    first = first.split()[0] if first.split() else ""
    last_word = last.split()[0] if last.split() else ""
    return f"{first} {last_word[0].upper()}." if last_word else first


def _commune(session: Session, code: str | None) -> str | None:
    return session.scalar(select(Commune.name).where(Commune.code == code)) if code else None


@router.get("/waybills/{token}", response_model=PublicWaybillVerification)
def verify_waybill(token: str, session: Database, response: Response) -> PublicWaybillVerification:
    response.headers["Cache-Control"] = "no-store"
    record = session.scalar(select(ServiceWaybill).where(ServiceWaybill.verification_token == token)) if len(token) <= MAX_TOKEN_LENGTH else None
    if record is None:
        raise HTTPException(404, "No encontramos esta carta de porte.")
    if record.content_hash is None:  # Frozen before hashes were stored (e.g. offline migration): persist, then verify.
        record.content_hash = snapshot_hash(record.snapshot)
        session.commit()
    service = session.get(Servicio, record.service_id)
    signed = [(role, row) for role, row in (("customer", record.customer_signature), ("provider", record.provider_signature)) if row]
    unmodified = snapshot_hash(record.snapshot) == record.content_hash
    return PublicWaybillVerification(
        number=f"CP-{record.service_id}",
        issued_at=WaybillContent.model_validate(record.snapshot).issued_at,
        status="Firmada por ambas partes" if len(signed) == 2 else "Pendiente de firma",
        signatures=[PublicWaybillSignature(role=role, name=_masked(session, row), signed_at=row["signed_at"]) for role, row in signed],
        origin_commune=_commune(session, service.form.origin_commune_code),
        destination_commune=_commune(session, service.form.destination_commune_code),
        verification_code=short_code(record.content_hash), verification_hash=record.content_hash, unmodified=unmodified,
        message="La carta no ha sido modificada" if unmodified else "Esta carta fue modificada después de firmarse.",
    )
