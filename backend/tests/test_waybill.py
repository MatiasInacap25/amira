from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from amira_api.auth import get_current_user, get_assured_user
from amira_api.main import app
from amira_api.models import Base, ParadaViaje, Usuario, Viaje, ViajeVehiculo
from amira_api.settings import Settings, get_settings
from test_provider_service_actions import call, db, fleet, GUS_AUTH  # noqa: F401
from test_provider_service_routes import CUSTOMER_AUTH, EMPLOYED_DRIVER_AUTH, OWNER_AUTH, OTHER_CUSTOMER_AUTH


def endpoint(service, side="customer"):
    return f"/api/{side}/services/{service.id}/waybill"


@pytest.fixture
def service(db, fleet):
    table = Base.metadata.tables.get("Service_Waybill")
    if table is not None:
        table.create(db.get_bind(), checkfirst=True)
    row = fleet.service_a
    row.form.estimated_weight = Decimal("26.50")
    row.form.package_count = 3
    row.form.description = "Tres cajas"
    row.customer.national_id = "12345678-5"
    row.provider_profile.legal_name = "Transportes Legal SpA"
    row.provider_profile.company_tax_id = "76111222-3"
    row.provider_profile.tax_address = "Oficina 12"
    db.add(Usuario(id=uuid4(), auth_user_id=OTHER_CUSTOMER_AUTH, first_name="Other", last_name="Customer",
                   email="other@example.test", role_id=row.customer.role_id))
    db.commit()
    return row


def test_document_freezes_content_and_records_authorized_signers(call, db, service, fleet):
    draft = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH)
    assert draft.status_code == 200
    assert draft.headers["cache-control"] == "no-store"
    body = draft.json()
    content = body["content"]
    assert body["number"] == f"CP-{service.id}"
    assert body["signatures"] == [] and body["canSign"] is True
    assert content["customer"] == {"name": "Casey Customer", "rut": "12345678-5", "address": "A, Santiago"}
    assert content["carrier"] == {"name": "Transportes Legal SpA", "rut": "76111222-3", "address": "Oficina 12"}
    assert content["consignee"]["address"] == content["destination"] == "B, Valparaíso"
    assert content["consignee"]["name"] == content["customer"]["name"]
    assert content["origin"] == content["issuePlace"] == "A, Santiago" and content["issuedAt"].endswith("Z")
    assert content["deliveryAt"].endswith("Z")
    assert Decimal(content["weightKg"]) == Decimal("26.50") and content["packageCount"] == 3
    assert Decimal(content["freightPrice"]) == Decimal("150000") and content["description"] == "Tres cajas"
    assert content["payer"] == "Pagado por el cargador a través de Amira"
    assert content["assignments"] == [{"driver": "Eli Employee", "plate": "ABCD12"}]
    assert "email" not in draft.text and "phone" not in draft.text

    for side, actor, status in [
        ("customer", OTHER_CUSTOMER_AUTH, 404), ("customer", OWNER_AUTH, 403),
        ("provider", GUS_AUTH, 404), ("provider", CUSTOMER_AUTH, 403),
    ]:
        assert call("GET", endpoint(service, side), as_auth_id=actor).status_code == status
        assert call("POST", endpoint(service, side), as_auth_id=actor, json={"confirm": True, "revision": body["revision"]}).status_code == status
    assert call("POST", endpoint(service), as_auth_id=CUSTOMER_AUTH, json={"confirm": False, "revision": body["revision"]}).status_code == 422
    first = call("POST", endpoint(service), as_auth_id=CUSTOMER_AUTH, json={"confirm": True, "revision": body["revision"]})
    assert first.status_code == 200
    signature = first.json()["signatures"][0]
    assert signature["role"] == "customer" and signature["userId"] == str(service.customer_id)
    assert signature["signedAt"].endswith("Z")
    assert first.json()["canSign"] is False

    service.form.description = "Edited later"
    service.customer.first_name = "Changed"
    service.provider_profile.legal_name = "Changed"
    db.commit()
    provider = call("GET", endpoint(service, "provider"), as_auth_id=EMPLOYED_DRIVER_AUTH).json()
    assert provider["content"] == content and provider["signatures"] == [signature]
    second = call("POST", endpoint(service, "provider"), as_auth_id=EMPLOYED_DRIVER_AUTH,
                  json={"confirm": True, "revision": provider["revision"]})
    assert second.status_code == 200
    signatures = second.json()["signatures"]
    assert signatures[1]["role"] == "provider" and signatures[1]["userId"] == str(fleet.eli_user.id)
    repeated = call("POST", endpoint(service, "provider"), as_auth_id=OWNER_AUTH,
                    json={"confirm": True, "revision": provider["revision"]})
    assert repeated.json()["signatures"] == signatures


def test_gate_requires_both_signatures_but_not_for_legacy_services(call, db, service, fleet):
    start = f"/api/provider/services/{service.id}/start"
    location = {"latitude": -33.45, "longitude": -70.65}
    rejected = call("POST", start, as_auth_id=OWNER_AUTH, json=location)
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Falta firmar la carta de porte."
    for side, actor in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH)]:
        draft = call("GET", endpoint(service, side), as_auth_id=actor).json()
        assert call("POST", endpoint(service, side), as_auth_id=actor,
                    json={"confirm": True, "revision": draft["revision"]}).status_code == 200
        if side == "customer":
            assert call("POST", start, as_auth_id=OWNER_AUTH, json=location).status_code == 409
    assert call("POST", start, as_auth_id=OWNER_AUTH, json=location).json()["status"] == "in_progress"

    legacy = fleet.service_same_day
    legacy.form.estimated_weight = Decimal("5")
    db.commit()
    draft = call("GET", endpoint(legacy), as_auth_id=CUSTOMER_AUTH).json()
    assert draft["content"]["packageCount"] is None
    assert call("POST", f"/api/provider/services/{legacy.id}/start", as_auth_id=OWNER_AUTH, json=location).status_code == 200


def test_signing_rejects_stale_preview_and_cancelled_service(call, db, service):
    path = endpoint(service)
    original = call("GET", path, as_auth_id=CUSTOMER_AUTH).json()
    service.form.description = "Updated cargo"
    db.commit()
    assert call("POST", path, as_auth_id=CUSTOMER_AUTH,
                json={"confirm": True, "revision": original["revision"]}).status_code == 409
    current = call("GET", path, as_auth_id=CUSTOMER_AUTH).json()
    assert current["signatures"] == [] and current["content"]["description"] == "Updated cargo"
    service.status = "cancelled"
    db.commit()
    assert call("POST", path, as_auth_id=CUSTOMER_AUTH,
                json={"confirm": True, "revision": current["revision"]}).status_code == 409


def test_admin_read_only_and_booking_carta_is_per_service(call, db, service, fleet, monkeypatch):
    other = fleet.service_same_day
    from sqlalchemy import select

    other.customer_id = db.scalar(select(Usuario.id).where(Usuario.auth_user_id == OTHER_CUSTOMER_AUTH))
    other.form.customer_id = other.customer_id
    trip = Viaje(id=uuid4(), profile_id=service.profile_id, origin="A", destination="B", status="published")
    db.add(trip)
    db.flush()
    db.add(ViajeVehiculo(trip_id=trip.id, vehicle_id=fleet.van.id, driver_id=fleet.eli.id))
    pickup = ParadaViaje(id=uuid4(), trip_id=trip.id, order=1, address="A")
    delivery = ParadaViaje(id=uuid4(), trip_id=trip.id, order=2, address="B",
                          estimated_at=datetime(2026, 10, 22, 18, tzinfo=timezone.utc))
    db.add_all([pickup, delivery])
    db.flush()
    for row in (service, other):
        row.trip_id, row.vehicle_id = trip.id, fleet.van.id
        row.pickup_stop_id, row.delivery_stop_id = pickup.id, delivery.id
    db.commit()
    first = call("GET", endpoint(service, "provider"), as_auth_id=OWNER_AUTH)
    assert first.status_code == 200
    second = call("GET", endpoint(other, "provider"), as_auth_id=OWNER_AUTH).json()
    assert first.json()["number"] != second["number"]
    assert first.json()["content"]["customer"]["name"] != second["content"]["customer"]["name"]
    assert first.json()["content"]["deliveryAt"] == "2026-10-22T18:00:00Z"

    monkeypatch.setitem(app.dependency_overrides, get_assured_user, lambda: app.dependency_overrides[get_current_user]())
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: Settings(_env_file=None, admin_user_ids={OTHER_CUSTOMER_AUTH}))
    path = f"/api/admin/operations/services/{service.id}/waybill"
    assert call("GET", path, as_auth_id=OWNER_AUTH).status_code == 403
    admin = call("GET", path, as_auth_id=OTHER_CUSTOMER_AUTH)
    assert admin.status_code == 200 and admin.json()["canSign"] is False
    assert admin.json()["content"] == first.json()["content"]


def test_provider_signing_rechecks_assignment_after_taking_service_lock(call, db, service, monkeypatch):
    from sqlalchemy import delete
    from amira_api.models import Servicio, ServicioAsignacion

    path = endpoint(service, "provider")
    draft = call("GET", path, as_auth_id=EMPLOYED_DRIVER_AUTH).json()
    service_id = service.id
    scalar = db.scalar

    def scalar_with_assignment_removed(statement, *args, **kwargs):
        result = scalar(statement, *args, **kwargs)
        # Simulate removal becoming visible after the lock statement's snapshot was taken.
        if statement._for_update_arg is not None and statement.column_descriptions[0]["entity"] is Servicio:
            db.execute(delete(ServicioAsignacion).where(ServicioAsignacion.service_id == service_id))
        return result

    with monkeypatch.context() as patch:
        patch.setattr(db, "scalar", scalar_with_assignment_removed)
        result = call("POST", path, as_auth_id=EMPLOYED_DRIVER_AUTH,
                      json={"confirm": True, "revision": draft["revision"]})
    assert result.status_code == 404
    assert call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()["signatures"] == []


def _assign(db, service, driver, vehicle):
    from sqlalchemy import delete
    from amira_api.models import ServicioAsignacion

    db.execute(delete(ServicioAsignacion).where(ServicioAsignacion.service_id == service.id))
    db.add(ServicioAsignacion(id=uuid4(), service_id=service.id, driver_id=driver.id, vehicle_id=vehicle.id,
                              assigned_by_user_id=service.customer_id))
    db.commit()
    db.expire_all()


def test_crew_is_live_when_customer_signs_before_assignment(call, db, service, fleet):
    from sqlalchemy import delete
    from amira_api.models import ServicioAsignacion

    db.execute(delete(ServicioAsignacion).where(ServicioAsignacion.service_id == service.id))
    db.commit()
    db.expire_all()
    draft = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()
    assert draft["content"]["assignments"] == []
    assert call("POST", endpoint(service), as_auth_id=CUSTOMER_AUTH,
                json={"confirm": True, "revision": draft["revision"]}).status_code == 200

    _assign(db, service, fleet.gus, fleet.van)
    provider = call("GET", endpoint(service, "provider"), as_auth_id=OWNER_AUTH).json()
    assert provider["content"]["assignments"] == [{"driver": "Gus Second", "plate": "ABCD12"}]
    assert provider["revision"] == draft["revision"]
    signed = call("POST", endpoint(service, "provider"), as_auth_id=OWNER_AUTH,
                  json={"confirm": True, "revision": draft["revision"]})
    assert signed.status_code == 200
    assert len(signed.json()["signatures"]) == 2


def test_crew_reassignment_after_both_signatures_is_reflected_and_keeps_signatures(call, db, service, fleet):
    for side, actor in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH)]:
        draft = call("GET", endpoint(service, side), as_auth_id=actor).json()
        assert call("POST", endpoint(service, side), as_auth_id=actor,
                    json={"confirm": True, "revision": draft["revision"]}).status_code == 200
    before = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()
    assert before["content"]["assignments"] == [{"driver": "Eli Employee", "plate": "ABCD12"}]

    _assign(db, service, fleet.gus, fleet.truck)
    after = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()
    assert after["content"]["assignments"] == [{"driver": "Gus Second", "plate": after["content"]["assignments"][0]["plate"]}]
    assert after["content"]["assignments"][0]["plate"] != "ABCD12"
    assert after["signatures"] == before["signatures"] and len(after["signatures"]) == 2
    assert {k: v for k, v in after["content"].items() if k != "assignments"} == \
        {k: v for k, v in before["content"].items() if k != "assignments"}


def test_legacy_snapshot_crew_is_ignored_on_read(call, db, service, fleet):
    from amira_api.models import ServiceWaybill

    draft = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()
    assert call("POST", endpoint(service), as_auth_id=CUSTOMER_AUTH,
                json={"confirm": True, "revision": draft["revision"]}).status_code == 200
    record = db.get(ServiceWaybill, service.id)
    record.snapshot = {**record.snapshot, "assignments": [{"driver": "Stale Person", "plate": "ZZZZ99"}]}
    db.commit()
    db.expire_all()
    body = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()
    assert body["content"]["assignments"] == [{"driver": "Eli Employee", "plate": "ABCD12"}]


def test_commune_is_appended_to_addresses_without_duplicating(call, db, service):
    service.form.origin = service.accepted_quotation.origin = "Av. Uno 123"
    service.form.destination = service.accepted_quotation.destination = "Calle Dos 45, VALPARAISO"
    service.form.origin_commune_code, service.form.destination_commune_code = "13101", "05101"
    db.commit()
    content = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()["content"]
    assert content["origin"] == content["issuePlace"] == content["customer"]["address"] == "Av. Uno 123, Santiago"
    assert content["destination"] == content["consignee"]["address"] == "Calle Dos 45, VALPARAISO"


def test_address_is_unchanged_without_commune_code(call, db, service):
    service.form.origin = service.accepted_quotation.origin = "Av. Uno 123"
    service.form.origin_commune_code = None
    db.commit()
    content = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()["content"]
    assert content["origin"] == content["issuePlace"] == "Av. Uno 123"


# --- Signature details, verification code and public verification (waybill-verification T1) ---

import re

from fastapi.testclient import TestClient
from sqlalchemy import select

from amira_api.db import get_db_session
from amira_api.models import ServiceWaybill


def _sign_both(call, service):
    out = {}
    for side, actor in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH)]:
        draft = call("GET", endpoint(service, side), as_auth_id=actor).json()
        out[side] = call("POST", endpoint(service, side), as_auth_id=actor,
                         json={"confirm": True, "revision": draft["revision"]}).json()
    return out


@pytest.fixture
def public(db):
    app.dependency_overrides[get_db_session] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db_session, None)


def test_signatures_carry_signer_rut_and_role(call, db, service, fleet):
    fleet.owner.national_id = "11111111-1"
    db.commit()
    both = _sign_both(call, service)
    first, second = both["provider"]["signatures"]
    assert (first["role"], first["rut"], first["name"]) == ("customer", "12345678-5", "Casey Customer")
    assert (second["role"], second["rut"], second["name"]) == ("provider", "11111111-1", "Pat Owner")
    assert first["signedAt"].endswith("Z") and second["signedAt"].endswith("Z")
    service.customer.national_id = None
    db.commit()
    again = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()["signatures"][0]
    assert again["rut"] == "12345678-5"  # frozen with the signature, not read live


def test_verification_code_exists_only_once_frozen_and_ignores_crew(call, db, service, fleet):
    draft = call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()
    assert draft["verificationHash"] is None and draft["verificationCode"] is None and draft["verificationToken"] is None
    signed = call("POST", endpoint(service), as_auth_id=CUSTOMER_AUTH,
                  json={"confirm": True, "revision": draft["revision"]}).json()
    digest = signed["verificationHash"]
    assert re.fullmatch(r"[a-f0-9]{64}", digest)
    assert signed["verificationCode"] == f"{digest[:4]}-{digest[4:8]}-{digest[8:12]}".upper()
    assert re.fullmatch(r"[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}", signed["verificationCode"])
    _assign(db, service, fleet.gus, fleet.truck)
    reread = call("GET", endpoint(service, "provider"), as_auth_id=OWNER_AUTH).json()
    assert reread["verificationHash"] == digest and reread["verificationCode"] == signed["verificationCode"]
    assert reread["verificationToken"] == signed["verificationToken"]


def test_token_is_random_urlsafe_and_created_once_at_first_signature(call, db, service):
    both = _sign_both(call, service)
    token = both["customer"]["verificationToken"]
    assert both["provider"]["verificationToken"] == token
    assert re.fullmatch(r"[A-Za-z0-9_-]{32,}", token) and str(service.id) not in token
    assert db.scalar(select(ServiceWaybill.verification_token)) == token


def test_public_verification_unknown_token_is_404(public, service):
    response = public.get("/api/public/waybills/not-a-real-token")
    assert response.status_code == 404
    assert response.json()["detail"] == "No encontramos esta carta de porte."


def test_public_verification_returns_only_allowed_fields(call, db, service, public):
    service.form.origin = "Calle Secreta 123"
    service.form.destination = "Avenida Privada 456"
    service.accepted_quotation.origin = "Calle Secreta 123"
    service.accepted_quotation.destination = "Avenida Privada 456"
    db.commit()
    pending = call("POST", endpoint(service), as_auth_id=CUSTOMER_AUTH, json={
        "confirm": True, "revision": call("GET", endpoint(service), as_auth_id=CUSTOMER_AUTH).json()["revision"]}).json()
    token = pending["verificationToken"]
    half = public.get(f"/api/public/waybills/{token}")
    assert half.status_code == 200 and half.json()["status"] == "Pendiente de firma"
    assert half.headers["cache-control"] == "no-store"
    both = _sign_both(call, service)["provider"]
    body = public.get(f"/api/public/waybills/{token}").json()
    assert set(body) == {"number", "issuedAt", "status", "signatures", "originCommune", "destinationCommune",
                         "verificationCode", "verificationHash", "unmodified", "message"}
    assert body["status"] == "Firmada por ambas partes" and body["number"] == f"CP-{service.id}"
    assert body["originCommune"] == "Santiago" and body["destinationCommune"] == "Valparaíso"
    assert [(s["role"], s["name"]) for s in body["signatures"]] == [("customer", "Casey C."), ("provider", "Pat O.")]
    assert all(set(s) == {"role", "name", "signedAt"} for s in body["signatures"])
    assert body["verificationHash"] == both["verificationHash"] and body["verificationCode"] == both["verificationCode"]
    assert body["unmodified"] is True and body["message"] == "La carta no ha sido modificada"
    raw = public.get(f"/api/public/waybills/{token}").text
    for secret in ("12345678-5", "76111222-3", "150000", "Calle Secreta", "Avenida Privada", "example.test",
                   "Transportes Legal", "Tres cajas", "ABCD12", "Eli Employee", "Oficina 12"):
        assert secret not in raw


def test_public_verification_reports_tampered_snapshot(call, db, service, public):
    token = _sign_both(call, service)["provider"]["verificationToken"]
    record = db.scalar(select(ServiceWaybill))
    record.snapshot = {**record.snapshot, "description": "Otra carga"}
    db.commit()
    body = public.get(f"/api/public/waybills/{token}").json()
    assert body["unmodified"] is False
    assert body["message"] == "Esta carta fue modificada después de firmarse."


def test_migration_backfill_hash_matches_the_application_hash(call, db, service):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[1] / "alembic/versions/20261201_0003_waybill_verification.py"
    spec = importlib.util.spec_from_file_location("waybill_verification_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    _sign_both(call, service)
    record = db.scalar(select(ServiceWaybill))
    from amira_api.waybill import snapshot_hash
    assert migration.snapshot_hash(record.snapshot) == snapshot_hash(record.snapshot) == record.content_hash
    assert (migration.revision, migration.down_revision) == ("20261201_0003", "20261201_0002")


def _load_migration():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[1] / "alembic/versions/20261201_0003_waybill_verification.py"
    spec = importlib.util.spec_from_file_location("waybill_verification_migration_2", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_backfill_hash_of_a_legacy_snapshot_matches_the_app_and_verifies(call, db, service, public):
    from amira_api.waybill import snapshot_hash

    token = _sign_both(call, service)["provider"]["verificationToken"]
    record = db.scalar(select(ServiceWaybill))
    legacy = {**record.snapshot, "assignments": [{"driver": "Eli Employee", "plate": "ABCD12"}], "legacy_field": "x"}
    record.snapshot = legacy
    db.commit()
    backfilled = _load_migration().snapshot_hash(legacy)
    assert backfilled == snapshot_hash(legacy)
    record.content_hash = backfilled
    db.commit()
    body = public.get(f"/api/public/waybills/{token}").json()
    assert body["unmodified"] is True and body["verificationHash"] == backfilled


def test_public_route_persists_the_hash_when_it_is_missing(call, db, service, public):
    from amira_api.waybill import snapshot_hash

    token = _sign_both(call, service)["provider"]["verificationToken"]
    record = db.scalar(select(ServiceWaybill))
    expected = snapshot_hash(record.snapshot)
    record.content_hash = None
    db.commit()
    body = public.get(f"/api/public/waybills/{token}")
    assert body.status_code == 200 and body.json()["unmodified"] is True
    assert body.json()["verificationHash"] == expected
    db.expire_all()
    assert db.scalar(select(ServiceWaybill.content_hash)) == expected
