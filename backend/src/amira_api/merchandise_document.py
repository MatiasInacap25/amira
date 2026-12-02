"""Customer tax document (guia de despacho or factura) required before a merchandise service starts.

The document is issued by the owner of the goods, so it is never generated here: the customer uploads it to the private
service evidence bucket and the provider side only reads it through short-lived signed URLs.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal, NamedTuple
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from amira_api.clock import utc_now
from amira_api.evidence_storage import EvidenceStorage, EvidenceStorageError, detect_photo_type, read_capped
from amira_api.models import Cotizacion, FormularioServicio, Servicio, TipoServicio
from amira_api.public_schemas import PublicResponse
from amira_api.settings import Settings

logger = logging.getLogger(__name__)

MERCHANDISE_SLUG = "mercaderia"
MISSING_MESSAGE = "Falta la guía de despacho o factura de la mercadería."
NOT_REQUIRED_MESSAGE = "Este servicio no requiere guía de despacho o factura."
CLOSED_MESSAGE = "La guía de despacho o factura solo se puede cambiar antes de iniciar el servicio."
SIZE_MESSAGE = "El documento es más grande que el tamaño permitido."
TYPE_MESSAGE = "El documento debe ser un PDF, JPEG, PNG o WebP."
STORAGE_MESSAGE = "No pudimos guardar el documento. Inténtalo nuevamente."
LINK_MESSAGE = "No pudimos crear el enlace del documento. Inténtalo nuevamente."
NOT_FOUND_MESSAGE = "No se encontró el documento."


class MerchandiseDocumentStatus(PublicResponse):
    uploaded_at: datetime


class MerchandiseDocumentUrl(PublicResponse):
    url: str
    expires_at: datetime
    kind: Literal["pdf", "image"]


class _DocumentType(NamedTuple):
    content_type: str
    extension: str


def _detect(head: bytes) -> _DocumentType | None:
    if head.startswith(b"%PDF-"):
        return _DocumentType("application/pdf", "pdf")
    image = detect_photo_type(head)
    return _DocumentType(image.content_type, image.extension) if image else None


def is_merchandise(session: Session, service_id: UUID) -> bool:
    slug = session.scalar(
        select(TipoServicio.slug)
        .join(FormularioServicio, FormularioServicio.service_type_id == TipoServicio.id)
        .join(Servicio, Servicio.form_id == FormularioServicio.id)
        .where(Servicio.id == service_id)
    )
    return slug == MERCHANDISE_SLUG


def require_merchandise_document(session: Session, service_id: UUID) -> None:
    """Start gate: a merchandise service cannot start without the customer's document. Other types are untouched."""
    if is_merchandise(session, service_id) and session.scalar(
        select(Servicio.merchandise_document_key).where(Servicio.id == service_id)
    ) is None:
        raise HTTPException(409, MISSING_MESSAGE)


def _ensure_open(session: Session, service_id: UUID) -> None:
    """The caller holds the service lock. Documents are accepted only for merchandise services that are confirmed and paid."""
    if not is_merchandise(session, service_id):
        raise HTTPException(409, NOT_REQUIRED_MESSAGE)
    status, quotation_status = session.execute(
        select(Servicio.status, Cotizacion.status)
        .join(Cotizacion, Cotizacion.id == Servicio.accepted_quotation_id)
        .where(Servicio.id == service_id)
    ).one()
    if status != "confirmed" or quotation_status != "paid":
        raise HTTPException(409, CLOSED_MESSAGE)


def _discard(storage: EvidenceStorage, key: str) -> None:
    """Best effort: an object that is no longer referenced is removed, and a failed delete is only logged."""
    try:
        storage.delete(key)
    except EvidenceStorageError:
        logger.warning("Could not delete the unreferenced merchandise document %s.", key, exc_info=True)


def store_merchandise_document(
    session: Session,
    service_id: UUID,
    lock_service: Callable[[], object],
    resolve_storage: Callable[[], EvidenceStorage],
    settings: Settings,
    document: UploadFile,
) -> MerchandiseDocumentStatus:
    """Validate, upload, then record the key under the service lock; the previous object is deleted after the commit."""
    lock_service()
    _ensure_open(session, service_id)
    # No transaction (or row lock) stays open while the file is read and uploaded.
    session.rollback()

    storage = resolve_storage()
    data = read_capped(document, settings.merchandise_document_max_bytes)
    if data is None:
        raise HTTPException(413, SIZE_MESSAGE)
    # The declared content type and filename are never trusted: the leading bytes decide.
    kind = _detect(data[:12])
    if kind is None:
        raise HTTPException(415, TYPE_MESSAGE)

    key = f"merchandise-documents/{service_id}/{uuid4()}.{kind.extension}"
    try:
        storage.upload(key, data, kind.content_type)
    except EvidenceStorageError as error:
        raise HTTPException(502, STORAGE_MESSAGE) from error

    try:
        lock_service()
        _ensure_open(session, service_id)  # The service may have started while the object was uploading.
        previous = session.scalar(select(Servicio.merchandise_document_key).where(Servicio.id == service_id))
        uploaded_at = utc_now()
        session.execute(
            update(Servicio).where(Servicio.id == service_id)
            .values(merchandise_document_key=key, merchandise_document_uploaded_at=uploaded_at)
        )
        session.commit()
    except Exception:
        session.rollback()
        _discard(storage, key)
        raise
    if previous is not None:
        _discard(storage, previous)
    return MerchandiseDocumentStatus(uploaded_at=uploaded_at)


def signed_merchandise_document(
    session: Session, service_id: UUID, visibility: tuple, resolve_storage: Callable[[], EvidenceStorage], ttl: int
) -> MerchandiseDocumentUrl:
    """Read URL for a service the caller may see. ``visibility`` are the same conditions the service detail applies."""
    row = session.execute(
        select(Servicio.merchandise_document_key).where(Servicio.id == service_id, *visibility)
    ).one_or_none()
    if row is None or row[0] is None:
        raise HTTPException(404, NOT_FOUND_MESSAGE)
    # Storage is resolved only now, so a viewer who cannot see the document gets 404 even when storage is unconfigured.
    key = row[0]
    try:
        url = resolve_storage().create_signed_url(key, ttl)
    except EvidenceStorageError as error:
        raise HTTPException(502, LINK_MESSAGE) from error
    return MerchandiseDocumentUrl(
        url=url, expires_at=utc_now() + timedelta(seconds=ttl),
        kind="pdf" if key.endswith(".pdf") else "image",
    )
