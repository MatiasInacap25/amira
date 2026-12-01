"""Tow requests ask for the towed vehicle instead of cargo data, and tow services have no carta de porte."""

from decimal import Decimal
from uuid import uuid4

import pytest

from amira_api.auth import AuthenticatedUser, get_current_user
from amira_api.db import get_db_session
from amira_api.main import app
from amira_api.models import Base, TipoServicio
from fastapi.testclient import TestClient
from test_provider_request_inbox import get_inbox, request_row
from test_provider_service_actions import db, fleet  # noqa: F401
from test_provider_service_routes import CUSTOMER_AUTH, EMPLOYED_DRIVER_AUTH, OWNER_AUTH
from test_public_provider_routes import PROFILE_ID, SERVICE_TYPE_ID, FakeResult, FakeSession, run_request

BASE = {
    "profileId": str(PROFILE_ID), "serviceTypeId": str(SERVICE_TYPE_ID), "origin": "Santiago", "destination": "Valparaíso",
    "originCommuneCode": "13101", "destinationCommuneCode": "05101",
}
VEHICLE = {"towedVehicleMake": "Toyota", "towedVehicleModel": "Yaris", "towedVehiclePlate": " abcd12 "}
NOT_REQUIRED = "Este servicio no requiere carta de porte."


def _session(slug: str) -> FakeSession:
    from test_public_provider_routes import ACCOUNT_ID

    return FakeSession([
        FakeResult(row=(ACCOUNT_ID, "client")), FakeResult(scalar=SERVICE_TYPE_ID),
        FakeResult(rows=[("13101",), ("05101",)]), FakeResult(scalar=slug),
    ])


def test_tow_request_needs_no_weight_or_packages_and_stores_the_vehicle():
    session = _session("grua")
    response = run_request("POST", "/api/service-requests", session, json_body=BASE | VEHICLE)

    assert response.status_code == 201
    created = session.added[0]
    assert (created.towed_vehicle_make, created.towed_vehicle_model, created.towed_vehicle_plate) == ("Toyota", "Yaris", "ABCD12")
    assert created.estimated_weight is None and created.package_count is None


@pytest.mark.parametrize(("field", "message"), [
    ("towedVehicleMake", "Ingresa la marca del vehículo a remolcar."),
    ("towedVehicleModel", "Ingresa el modelo del vehículo a remolcar."),
    ("towedVehiclePlate", "Ingresa la patente del vehículo a remolcar."),
])
def test_tow_request_requires_make_model_and_plate(field, message):
    session = _session("grua")
    response = run_request("POST", "/api/service-requests", session, json_body=BASE | VEHICLE | {field: "  "})

    assert response.status_code == 422
    assert message in response.text and "peso" not in response.text
    assert session.added == []


def test_tow_plate_is_capped_at_ten_characters():
    response = run_request("POST", "/api/service-requests", _session("grua"), json_body=BASE | VEHICLE | {"towedVehiclePlate": "A" * 11})
    assert response.status_code == 422


def test_other_service_types_still_require_weight_and_packages_and_ignore_vehicle_data():
    response = run_request("POST", "/api/service-requests", _session("mudanzas"), json_body=BASE | VEHICLE)
    assert response.status_code == 422
    assert "Ingresa un peso estimado mayor que cero (kg)." in response.text
    assert "Ingresa el número de bultos (al menos uno)." in response.text

    session = _session("mudanzas")
    ok = run_request("POST", "/api/service-requests", session, json_body=BASE | VEHICLE | {"estimatedWeight": 5, "packageCount": 1})
    assert ok.status_code == 201 and session.added[0].towed_vehicle_plate is None


def test_provider_request_views_show_the_vehicle():
    row = request_row(towed_vehicle_make="Toyota", towed_vehicle_model="Yaris", towed_vehicle_plate="ABCD12")
    response, statements = get_inbox("/api/provider/requests", [row])
    item = response.json()["items"][0]
    assert (item["towedVehicleMake"], item["towedVehicleModel"], item["towedVehiclePlate"]) == ("Toyota", "Yaris", "ABCD12")
    assert all('"Vehiculo_Remolcado_Patente"' in sql for sql in statements if "count(" not in sql.lower() and "group by" not in sql.lower())
    assert get_inbox("/api/provider/requests", [request_row()])[0].json()["items"][0]["towedVehiclePlate"] is None


class Api:
    def __init__(self):
        self.client = TestClient(app)

    def send(self, method, path, auth, **kwargs):
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=auth, email="c@example.test", session_id=uuid4(), assurance="aal2",
            authentication_methods=frozenset({"password", "phone"}),
        )
        return self.client.request(method, path, **kwargs)


@pytest.fixture
def api(db):  # noqa: F811
    app.dependency_overrides[get_db_session] = lambda: db
    yield Api()
    app.dependency_overrides.pop(get_db_session, None)
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def cargo(db, fleet):  # noqa: F811
    """service_a with a complete cargo declaration, so the carta de porte gate applies to it."""
    Base.metadata.tables["Service_Waybill"].create(db.get_bind(), checkfirst=True)
    fleet.service_a.form.estimated_weight, fleet.service_a.form.package_count = Decimal("10"), 2
    db.commit()
    return fleet.service_a


def _make_tow(db, service):
    kind = TipoServicio(id=uuid4(), name="Servicios de grúa", slug="grua")
    db.add(kind)
    db.flush()
    service.form.service_type_id = kind.id
    service.form.towed_vehicle_make, service.form.towed_vehicle_model, service.form.towed_vehicle_plate = "Toyota", "Yaris", "ABCD12"
    db.commit()


def test_tow_service_has_no_waybill_for_any_party(api, db, cargo):
    _make_tow(db, cargo)
    for side, auth in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH)]:
        path = f"/api/{side}/services/{cargo.id}/waybill"
        for method, kwargs in [("GET", {}), ("POST", {"json": {"confirm": True, "revision": "0" * 64}})]:
            response = api.send(method, path, auth, **kwargs)
            assert response.status_code == 404 and response.json()["detail"] == NOT_REQUIRED


def test_tow_service_starts_without_signatures_but_other_types_stay_blocked(api, db, cargo, fleet):
    start = lambda service: api.send("POST", f"/api/provider/services/{service.id}/start", OWNER_AUTH,
                                     json={"latitude": -33.45, "longitude": -70.65})
    blocked = start(cargo)
    assert blocked.status_code == 409 and blocked.json()["detail"] == "Falta firmar la carta de porte."

    _make_tow(db, cargo)
    assert start(cargo).json()["status"] == "in_progress"


def test_service_detail_flags_the_waybill_and_shows_the_towed_vehicle(api, db, cargo):
    for side, auth in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH)]:
        body = api.send("GET", f"/api/{side}/services/{cargo.id}", auth).json()
        assert body["waybillRequired"] is True and body["towedVehicle"] is None
    _make_tow(db, cargo)
    for side, auth in [("customer", CUSTOMER_AUTH), ("provider", OWNER_AUTH), ("provider", EMPLOYED_DRIVER_AUTH)]:
        body = api.send("GET", f"/api/{side}/services/{cargo.id}", auth).json()
        assert body["waybillRequired"] is False
        assert body["towedVehicle"] == {"make": "Toyota", "model": "Yaris", "plate": "ABCD12"}
