"""Merchandise tax document (guia de despacho or factura): upload, read and the start gate."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from amira_api.auth import AuthenticatedUser, get_assured_user, get_current_user
from amira_api.db import get_db_session
from amira_api.evidence_storage import get_evidence_storage_resolver
from amira_api.main import app
from amira_api.models import Base, Servicio, TipoServicio, Usuario
from amira_api.settings import Settings, get_settings
from test_provider_service_actions import GUS_AUTH, OUTSIDER_AUTH, db, fleet  # noqa: F401
from test_provider_service_routes import CUSTOMER_AUTH, EMPLOYED_DRIVER_AUTH, OTHER_CUSTOMER_AUTH, OWNER_AUTH
from test_service_completion import FakeEvidenceStorage

PDF = b"%PDF-1.7 factura"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"0" * 32
MISSING = "Falta la guía de despacho o factura de la mercadería."
LOCATION = {"latitude": -33.45, "longitude": -70.65}


class Api:
    def __init__(self, db, storage, settings_kwargs):
        self.client, self.storage, self.settings_kwargs = TestClient(app), storage, settings_kwargs

    def send(self, method, path, *, auth, **kwargs):
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=auth, email="caller@example.test", session_id=uuid4(), assurance="aal2",
            authentication_methods=frozenset({"password", "phone"}),
        )
        return self.client.request(method, path, **kwargs)

    def upload(self, service, data=PDF, *, auth=CUSTOMER_AUTH, name="guia.pdf", content_type="application/pdf"):
        return self.send("POST", f"/api/customer/services/{service.id}/merchandise-document", auth=auth,
                         files={"document": (name, data, content_type)})

    def start(self, service, auth=OWNER_AUTH):
        return self.send("POST", f"/api/provider/services/{service.id}/start", auth=auth, json=LOCATION)


@pytest.fixture
def api(db, fleet):  # noqa: F811
    storage, settings_kwargs = FakeEvidenceStorage(), {}
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_evidence_storage_resolver] = lambda: (lambda: storage)
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, **settings_kwargs)
    yield Api(db, storage, settings_kwargs)
    for dependency in (get_db_session, get_current_user, get_evidence_storage_resolver, get_settings, get_assured_user):
        app.dependency_overrides.pop(dependency, None)


@pytest.fixture
def cargo(db, fleet):  # noqa: F811
    """service_a, confirmed and paid, turned into a "Transporte de mercadería" service."""
    kind = TipoServicio(id=uuid4(), name="Transporte de mercadería", slug="mercaderia")
    db.add(kind)
    db.flush()
    fleet.service_a.form.service_type_id = kind.id
    fleet.service_a.accepted_quotation.service_type_id = kind.id
    # A second customer who owns nothing here; admin_user_ids also uses this account.
    db.add(Usuario(id=uuid4(), auth_user_id=OTHER_CUSTOMER_AUTH, first_name="Other", last_name="Customer",
                   email="other@example.test", role_id=fleet.service_a.customer.role_id))
    db.commit()
    return fleet.service_a


def _key(db, service):
    db.expire_all()
    return db.scalar(select(Servicio.merchandise_document_key).where(Servicio.id == service.id))


@pytest.mark.parametrize(
    ("data", "content_type", "extension"),
    [(PDF, "application/pdf", "pdf"), (JPEG, "image/jpeg", "jpg"), (PNG, "image/png", "png"), (WEBP, "image/webp", "webp")],
)
def test_customer_uploads_a_valid_document_by_magic_bytes(api, db, cargo, data, content_type, extension):
    # The declared type is ignored: bytes decide.
    response = api.upload(cargo, data, name="x.bin", content_type="application/octet-stream")

    assert response.status_code == 200
    assert response.json()["uploadedAt"].endswith("Z") or "+" in response.json()["uploadedAt"]
    (key, (stored, stored_type)), = api.storage.uploads.items()
    assert key.startswith(f"merchandise-documents/{cargo.id}/") and key.endswith(f".{extension}")
    assert stored == data and stored_type == content_type
    assert _key(db, cargo) == key


def test_wrong_type_is_415_and_oversize_is_413_and_nothing_is_stored(api, db, cargo):
    assert api.upload(cargo, b"MZ not a document", content_type="application/pdf").status_code == 415
    api.settings_kwargs["merchandise_document_max_bytes"] = 20
    assert api.upload(cargo, PDF + b"0" * 40).status_code == 413
    assert api.storage.uploads == {} and _key(db, cargo) is None


def test_only_the_service_customer_can_upload(api, db, cargo):
    assert api.upload(cargo, auth=OTHER_CUSTOMER_AUTH).status_code == 404
    assert api.upload(cargo, auth=OWNER_AUTH).status_code == 403
    assert api.upload(cargo, auth=EMPLOYED_DRIVER_AUTH).status_code == 403
    assert api.storage.uploads == {} and _key(db, cargo) is None


def test_upload_is_refused_for_other_service_types_and_after_the_service_starts(api, db, cargo, fleet):
    # service_same_day keeps its "mudanzas" type.
    assert api.upload(fleet.service_same_day).status_code == 409
    assert api.upload(cargo).status_code == 200
    assert api.start(cargo).status_code == 200
    again = api.upload(cargo, PNG)
    assert again.status_code == 409
    assert len(api.storage.uploads) == 1


def test_replacing_stores_the_new_object_and_deletes_the_previous_after_commit(api, db, cargo):
    api.upload(cargo, PDF)
    first = _key(db, cargo)
    assert api.upload(cargo, PNG).status_code == 200
    second = _key(db, cargo)
    assert second != first and second.endswith(".png")
    assert api.storage.deleted == [first]

    api.storage.fail_delete = True
    assert api.upload(cargo, JPEG).status_code == 200  # best-effort cleanup never fails the request
    assert _key(db, cargo).endswith(".jpg")


def test_failed_storage_upload_is_502_and_records_nothing(api, db, cargo):
    api.storage.fail_upload = True
    assert api.upload(cargo).status_code == 502
    assert _key(db, cargo) is None


def test_signed_url_is_short_lived_and_limited_to_the_service_parties(api, db, cargo, monkeypatch):
    path_customer = f"/api/customer/services/{cargo.id}/merchandise-document"
    path_provider = f"/api/provider/services/{cargo.id}/merchandise-document"
    assert api.send("GET", path_customer, auth=CUSTOMER_AUTH).status_code == 404  # nothing uploaded yet
    api.upload(cargo)
    key = _key(db, cargo)

    for path, auth in [(path_customer, CUSTOMER_AUTH), (path_provider, OWNER_AUTH), (path_provider, EMPLOYED_DRIVER_AUTH)]:
        response = api.send("GET", path, auth=auth)
        assert response.status_code == 200, (path, auth)
        assert key in response.json()["url"] and "key" not in response.json()
        assert response.json()["kind"] == "pdf"
        assert response.headers["cache-control"] == "no-store"
    assert api.storage.signed[-1] == (key, 300)
    api.settings_kwargs["merchandise_document_url_ttl_seconds"] = 60
    api.send("GET", path_customer, auth=CUSTOMER_AUTH)
    assert api.storage.signed[-1] == (key, 60)

    assert api.send("GET", path_customer, auth=OTHER_CUSTOMER_AUTH).status_code == 404
    assert api.send("GET", path_provider, auth=OUTSIDER_AUTH).status_code == 404
    assert api.send("GET", path_provider, auth=GUS_AUTH).status_code == 404  # same company, not assigned

    monkeypatch.setitem(app.dependency_overrides, get_assured_user, lambda: app.dependency_overrides[get_current_user]())
    api.settings_kwargs["admin_user_ids"] = {OTHER_CUSTOMER_AUTH}
    admin_path = f"/api/admin/operations/services/{cargo.id}/merchandise-document"
    assert api.send("GET", admin_path, auth=OWNER_AUTH).status_code == 403
    assert key in api.send("GET", admin_path, auth=OTHER_CUSTOMER_AUTH).json()["url"]

    assert api.upload(cargo, JPEG).status_code == 200
    assert api.send("GET", path_provider, auth=OWNER_AUTH).json()["kind"] == "image"


def test_service_detail_tells_each_side_whether_the_document_is_required_and_uploaded(api, db, cargo, fleet):
    for side, auth in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH)]:
        body = api.send("GET", f"/api/{side}/services/{cargo.id}", auth=auth).json()
        assert body["merchandiseDocumentRequired"] is True and body["merchandiseDocumentUploadedAt"] is None
    api.upload(cargo)
    for side, auth in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH)]:
        body = api.send("GET", f"/api/{side}/services/{cargo.id}", auth=auth).json()
        assert body["merchandiseDocumentUploadedAt"] is not None
        assert "merchandiseDocumentKey" not in body and "merchandise-documents" not in str(body)
    other = api.send("GET", f"/api/customer/services/{fleet.service_same_day.id}", auth=CUSTOMER_AUTH).json()
    assert other["merchandiseDocumentRequired"] is False and other["merchandiseDocumentUploadedAt"] is None


def test_start_without_the_document_is_409_for_merchandise_and_works_with_it(api, db, cargo):
    rejected = api.start(cargo)
    assert rejected.status_code == 409 and rejected.json()["detail"] == MISSING
    db.expire_all()
    assert db.get(Servicio, cargo.id).status == "confirmed"

    api.upload(cargo)
    assert api.start(cargo).json()["status"] == "in_progress"


def test_start_of_other_service_types_does_not_need_the_document(api, fleet):
    # Previous behaviour: a "mudanzas" service starts without any merchandise document.
    assert api.start(fleet.service_a).json()["status"] == "in_progress"


def test_merchandise_still_needs_the_carta_de_porte_signatures(api, db, cargo):
    from decimal import Decimal

    table = Base.metadata.tables["Service_Waybill"]
    table.create(db.get_bind(), checkfirst=True)
    cargo.form.estimated_weight, cargo.form.package_count = Decimal("10"), 2
    db.commit()
    api.upload(cargo)
    response = api.start(cargo)
    assert response.status_code == 409 and response.json()["detail"] == "Falta firmar la carta de porte."
