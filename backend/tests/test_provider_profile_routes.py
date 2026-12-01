"""Provider profile settings over an in-memory database.

Only the owner of a provider ``Perfil`` (company owner or independent driver) may read or change it. Clients,
company-employed drivers, and accounts without a profile get 403 on every profile route.
"""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from amira_api.auth import AuthenticatedUser, get_current_user, get_verified_user
from amira_api.clock import utc_now
from amira_api.provider_contract import CURRENT_CONTRACT
from amira_api.provider_insurance import chile_today
from amira_api.db import get_db_session
from amira_api.main import app
from amira_api.settings import Settings, get_settings
from amira_api.models import AceptacionContrato, Base, PolizaSeguro, Perfil, RolPerfil, RolUsuario, ServicioDisponible, TipoServicio, Usuario
from chat_support import _register_btrim
from driver_verification_support import verify_driver

CLIENT_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000001")
OWNER_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000002")
COMPANY_DRIVER_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000003")
INDEPENDENT_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000004")
UNKNOWN_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000005")

COMMUNE_SANTIAGO = "13101"
COMMUNE_PROVIDENCIA = "13123"
SERVICE_MOVING = UUID("9e1b6c42-0a7d-4f3e-8b51-000000000001")
SERVICE_FLATBED = UUID("9e1b6c42-0a7d-4f3e-8b51-000000000002")


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _register_btrim)
    tables = ("Rol_Usuario", "Usuario", "Rol_Perfil", "Perfil", "Servicios_Disponibles", "Verificacion_Identidad",
              "Aceptacion_Contrato", "Poliza_Seguro")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[name] for name in tables])
    with engine.begin() as connection:
        connection.execute(text(
            'CREATE TABLE IF NOT EXISTS "Regiones" ("Codigo" VARCHAR(2) PRIMARY KEY, "Nombre" VARCHAR(120) NOT NULL, "Orden" SMALLINT NOT NULL)'
        ))
        connection.execute(text(
            'CREATE TABLE "Comunas" ("Codigo" VARCHAR(5) PRIMARY KEY, "Codigo_Region" VARCHAR(2) NOT NULL, "Nombre" VARCHAR(120) NOT NULL)'
        ))
        connection.execute(text(
            'CREATE TABLE "Tipos_Servicio" ("ID" CHAR(32) PRIMARY KEY, "Nombre_servicio" VARCHAR(120) NOT NULL, "Slug" VARCHAR(120) NOT NULL, "Descripcion" TEXT, "Fecha_Desactivacion" DATETIME)'
        ))
        connection.execute(text(
            f"INSERT INTO \"Comunas\" VALUES ('{COMMUNE_SANTIAGO}', '13', 'Santiago'), "
            f"('{COMMUNE_PROVIDENCIA}', '13', 'Providencia')"
        ))
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def call(db):
    app.dependency_overrides[get_db_session] = lambda: db
    client = TestClient(app)

    def request(method: str, path: str, *, as_auth_id: UUID, json: dict | None = None):
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=as_auth_id,
            email="caller@example.test",
            session_id=uuid4(),
            assurance="aal2",
            authentication_methods=frozenset({"password", "phone"}),
        )
        return client.request(method, path, json=json)

    yield request
    app.dependency_overrides.pop(get_db_session, None)
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def scenario(db: Session):
    roles = {code: RolUsuario(id=uuid4(), name=code, code=code)
             for code in ("client", "company_owner", "company_driver", "independent_driver")}
    profile_roles = {code: RolPerfil(id=uuid4(), name=code, code=code) for code in ("company", "independent_driver")}
    db.add_all([*roles.values(), *profile_roles.values()])

    def user(auth_id: UUID, first: str, role: str) -> Usuario:
        row = Usuario(id=uuid4(), auth_user_id=auth_id, first_name=first, last_name="Test",
                      email=f"{first.lower()}@example.test", role_id=roles[role].id)
        db.add(row)
        return row

    owner = user(OWNER_AUTH, "Pat", "company_owner")
    independent = user(INDEPENDENT_AUTH, "Dana", "independent_driver")
    user(CLIENT_AUTH, "Casey", "client")
    user(COMPANY_DRIVER_AUTH, "Eli", "company_driver")
    independent.national_id = "11111111-1"
    company = Perfil(id=uuid4(), owner_user_id=owner.id, name="Transportes Norte", kind="company", company_tax_id="76111222-3",
                     role_id=profile_roles["company"].id)
    solo = Perfil(id=uuid4(), owner_user_id=independent.id, name="Dana Fletes", kind="independent_driver",
                  role_id=profile_roles["independent_driver"].id)
    for profile in (company, solo):
        profile.activity_certificate_key = f"activity-certificates/{profile.id}/fixture.pdf"
    db.add_all([company, solo])
    db.add_all([
        TipoServicio(id=SERVICE_MOVING, name="Mudanza", slug="mudanza"),
        TipoServicio(id=SERVICE_FLATBED, name="Camion plataforma", slug="camion-plataforma"),
    ])
    db.commit()
    return {"company": company, "solo": solo}


def _service_ids(db: Session, profile: Perfil) -> set[UUID]:
    rows = db.execute(select(ServicioDisponible.service_type_id).where(ServicioDisponible.profile_id == profile.id))
    return set(rows.scalars())


def _profile_body(**overrides) -> dict:
    # Every field is sent explicitly, as the form does; name is only valid for company profiles.
    body = {
        "name": "Transportes Norte",
        "description": "Fletes en Santiago",
        "commune_code": COMMUNE_SANTIAGO,
        "service_type_ids": [str(SERVICE_MOVING)],
    }
    body.update(overrides)
    return body


def _without(body: dict, *fields: str) -> dict:
    return {key: value for key, value in body.items() if key not in fields}


def _comply(db, profile):
    """The current contract accepted and an approved policy valid today: the two non-tax publishing requirements."""
    if db.scalar(select(AceptacionContrato.id).where(AceptacionContrato.profile_id == profile.id)) is None:
        db.add(AceptacionContrato(id=uuid4(), profile_id=profile.id, accepted_by_user_id=profile.owner_user_id,
                                  contract_version=CURRENT_CONTRACT.version, accepted_at=utc_now()))
        db.add(PolizaSeguro(
            id=uuid4(), profile_id=profile.id, insurer="Seguros Andes", policy_number="POL-1", coverage_type="carga",
            insured_amount=1_000_000, valid_from=chile_today() - timedelta(days=10),
            valid_to=chile_today() + timedelta(days=200), pdf_storage_key="insurance-policies/x.pdf", status="approved",
        ))
    db.commit()


def _verify_tax(db, profile):
    profile.tax_status = "verified"
    profile.boleta_enabled_declared = True
    profile.boleta_enabled_declared_at = utc_now()
    db.commit()
    _comply(db, profile)


def _save_and_publish_company(call, db, scenario):
    _verify_tax(db, scenario["company"])
    assert call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body()).status_code == 200
    assert call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH).status_code == 200


@pytest.mark.parametrize("auth_id", [CLIENT_AUTH, COMPANY_DRIVER_AUTH, UNKNOWN_AUTH])
@pytest.mark.parametrize(("method", "path", "body"), [
    ("GET", "/api/provider/profile", None),
    ("PUT", "/api/provider/profile", _profile_body()),
    ("POST", "/api/provider/profile/publish", None),
    ("POST", "/api/provider/profile/unpublish", None),
])
def test_profile_routes_reject_non_owners_with_403(call, scenario, auth_id, method, path, body):
    response = call(method, path, as_auth_id=auth_id, json=body)

    assert response.status_code == 403


def test_get_profile_returns_shape_and_every_missing_item_for_a_new_company(call, scenario):
    response = call("GET", "/api/provider/profile", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    assert response.json() == {
        "name": "Transportes Norte",
        "kind": "company",
        "description": None,
        "commune_code": None,
        "service_type_ids": [],
        "published": False,
        "missing": ["description", "commune", "service_types", "tax_verification", "contract", "insurance"],
    }


def test_put_profile_saves_fields_and_replaces_service_rows(call, db, scenario):
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        name="Transportes Sur",
        service_type_ids=[str(SERVICE_MOVING), str(SERVICE_FLATBED), str(SERVICE_MOVING)],
    ))

    assert response.status_code == 200
    assert response.json()["service_type_ids"] == [str(SERVICE_MOVING), str(SERVICE_FLATBED)]
    assert response.json()["missing"] == ["tax_verification", "contract", "insurance"]
    db.refresh(company)
    assert company.name == "Transportes Sur"
    assert company.description == "Fletes en Santiago"
    assert company.commune_code == COMMUNE_SANTIAGO
    assert _service_ids(db, company) == {SERVICE_MOVING, SERVICE_FLATBED}

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        service_type_ids=[str(SERVICE_FLATBED)],
    ))

    assert response.status_code == 200
    assert _service_ids(db, company) == {SERVICE_FLATBED}


@pytest.mark.parametrize("omitted", ["description", "commune_code", "service_type_ids", "name"])
def test_put_profile_rejects_an_omitted_field_without_clearing_saved_data(call, db, scenario, omitted):
    company = scenario["company"]
    _save_and_publish_company(call, db, scenario)

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_without(_profile_body(), omitted))

    assert response.status_code == 422
    db.refresh(company)
    assert company.name == "Transportes Norte"
    assert company.description == "Fletes en Santiago"
    assert company.commune_code == COMMUNE_SANTIAGO
    assert _service_ids(db, company) == {SERVICE_MOVING}
    assert company.public_activated_at is not None


def test_put_profile_saves_an_independent_driver_without_a_name(call, db, scenario):
    solo = scenario["solo"]

    response = call("PUT", "/api/provider/profile", as_auth_id=INDEPENDENT_AUTH,
                    json=_without(_profile_body(), "name"))

    assert response.status_code == 200
    assert response.json()["name"] == "Dana Fletes"
    db.refresh(solo)
    assert solo.description == "Fletes en Santiago"


def test_put_profile_rejects_explicit_null_company_name_without_writing(call, db, scenario):
    company = scenario["company"]
    _save_and_publish_company(call, db, scenario)

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(name=None))

    assert response.status_code == 422
    assert response.json()["detail"] == "Company profiles require a name."
    db.refresh(company)
    assert company.name == "Transportes Norte"
    assert company.description == "Fletes en Santiago"
    assert company.public_activated_at is not None


def test_put_profile_keeps_today_behavior_for_null_name_on_independent_driver(call, db, scenario):
    solo = scenario["solo"]

    response = call("PUT", "/api/provider/profile", as_auth_id=INDEPENDENT_AUTH, json=_profile_body(name=None))

    assert response.status_code == 200
    db.refresh(solo)
    assert solo.name == "Dana Fletes"


def test_explicit_nulls_and_empty_service_list_still_save_as_a_draft(call, db, scenario):
    company = scenario["company"]
    _save_and_publish_company(call, db, scenario)

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        description=None,
        commune_code=None,
        service_type_ids=[],
    ))

    assert response.status_code == 200
    assert response.json()["published"] is False
    assert response.json()["missing"] == ["description", "commune", "service_types"]
    db.refresh(company)
    assert company.name == "Transportes Norte"
    assert company.description is None
    assert company.commune_code is None
    assert _service_ids(db, company) == set()


def test_put_profile_rejects_unknown_commune_without_writing(call, db, scenario):
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        commune_code="99999",
    ))

    assert response.status_code == 422
    db.refresh(company)
    assert company.commune_code is None
    assert _service_ids(db, company) == set()


@pytest.mark.parametrize("commune_code", ["1310", "131011", "13l01", " 13101"])
def test_put_profile_rejects_commune_codes_that_are_not_five_digits(call, db, scenario, commune_code):
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        commune_code=commune_code,
    ))

    assert response.status_code == 422
    db.refresh(company)
    assert company.commune_code is None


def test_put_profile_rejects_unknown_service_type_without_writing(call, db, scenario):
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        service_type_ids=[str(uuid4())],
    ))

    assert response.status_code == 422
    db.refresh(company)
    assert company.commune_code is None
    assert _service_ids(db, company) == set()


@pytest.mark.parametrize("name", ["Dana Fletes", "   "])
def test_put_profile_rejects_name_for_independent_driver(call, db, scenario, name):
    solo = scenario["solo"]

    response = call("PUT", "/api/provider/profile", as_auth_id=INDEPENDENT_AUTH, json=_profile_body(name=name))

    assert response.status_code == 422
    db.refresh(solo)
    assert solo.name == "Dana Fletes"


@pytest.mark.parametrize("name", ["", "   ", "x" * 161])
def test_put_profile_rejects_blank_or_oversized_company_name(call, scenario, name):
    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(name=name))

    assert response.status_code == 422


def test_put_profile_rejects_oversized_description(call, scenario):
    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(description="d" * 2001))

    assert response.status_code == 422


def test_put_profile_rejects_2001_useful_description_characters_even_with_surrounding_spaces(call, db, scenario):
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH,
                    json=_profile_body(description=" " + "d" * 2001 + "  "))

    assert response.status_code == 422
    db.refresh(company)
    assert company.description is None


def test_put_profile_accepts_2000_useful_description_characters_and_stores_them_stripped(call, db, scenario):
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH,
                    json=_profile_body(description="  " + "d" * 2000 + "\n "))

    assert response.status_code == 200
    assert response.json()["description"] == "d" * 2000
    db.refresh(company)
    assert company.description == "d" * 2000


def test_put_profile_accepts_160_useful_name_characters_and_stores_them_stripped(call, db, scenario):
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH,
                    json=_profile_body(name="  " + "n" * 160 + " "))

    assert response.status_code == 200
    db.refresh(company)
    assert company.name == "n" * 160


def test_publish_reports_every_missing_item_in_order(call, db, scenario):
    response = call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == [
        "description", "commune", "service_types", "tax_verification", "contract", "insurance",
    ]
    db.refresh(scenario["company"])
    assert scenario["company"].public_activated_at is None


def test_publish_reports_only_the_missing_commune(call, db, scenario):
    _verify_tax(db, scenario["company"])
    call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(commune_code=None))

    response = call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["commune"]


def test_publish_sets_activation_once_and_keeps_the_original_timestamp(call, db, scenario):
    _verify_tax(db, scenario["company"])
    assert call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body()).status_code == 200

    first = call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)
    db.refresh(scenario["company"])
    activated_at = scenario["company"].public_activated_at
    second = call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)

    assert first.status_code == 200
    assert first.json()["published"] is True
    assert first.json()["missing"] == []
    assert activated_at is not None
    assert second.status_code == 200
    db.refresh(scenario["company"])
    assert scenario["company"].public_activated_at == activated_at


def test_publish_requires_a_description(call, db, scenario):
    _verify_tax(db, scenario["company"])
    call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(description=None))

    response = call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["description"]


def test_whitespace_only_description_counts_as_missing(call, db, scenario):
    _verify_tax(db, scenario["company"])
    saved = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(description="   "))

    response = call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)

    assert saved.status_code == 200
    assert saved.json()["description"] is None
    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["description"]


def test_publish_requires_at_least_one_service_type(call, db, scenario):
    _verify_tax(db, scenario["company"])
    call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(service_type_ids=[]))

    response = call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["service_types"]


@pytest.mark.parametrize("incomplete_body", [
    _profile_body(description=None),
    _profile_body(commune_code=None),
    _profile_body(service_type_ids=[]),
])
def test_put_that_leaves_published_profile_incomplete_unpublishes_it(call, db, scenario, incomplete_body):
    _verify_tax(db, scenario["company"])
    assert call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body()).status_code == 200
    assert call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH).status_code == 200

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=incomplete_body)

    assert response.status_code == 200
    assert response.json()["published"] is False
    assert response.json()["missing"]
    db.refresh(scenario["company"])
    assert scenario["company"].public_activated_at is None


def test_complete_put_keeps_a_published_profile_published_with_its_timestamp(call, db, scenario):
    _verify_tax(db, scenario["company"])
    call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body())
    call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)
    db.refresh(scenario["company"])
    activated_at = scenario["company"].public_activated_at

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(description="Nuevo texto"))

    assert response.status_code == 200
    assert response.json()["published"] is True
    assert response.json()["missing"] == []
    db.refresh(scenario["company"])
    assert scenario["company"].public_activated_at == activated_at


def test_unknown_service_type_mid_list_leaves_profile_and_services_unchanged(call, db, scenario):
    call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body())
    company = scenario["company"]

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        description="Cambio que no debe guardarse",
        service_type_ids=[str(SERVICE_FLATBED), str(uuid4()), str(SERVICE_MOVING)],
    ))

    assert response.status_code == 422
    db.refresh(company)
    assert company.description == "Fletes en Santiago"
    assert _service_ids(db, company) == {SERVICE_MOVING}


def test_profile_id_in_body_is_rejected(call, db, scenario):
    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        profile_id=str(uuid4()),
    ))

    assert response.status_code == 422


@pytest.mark.parametrize(("method", "path", "body"), [
    ("GET", "/api/provider/profile", None),
    ("PUT", "/api/provider/profile", _profile_body()),
    ("POST", "/api/provider/profile/publish", None),
    ("POST", "/api/provider/profile/unpublish", None),
])
def test_aal1_session_is_forbidden_on_every_profile_route(db, scenario, method, path, body):
    # Overrides only the token check so the real assurance boundary in get_current_user runs.
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_verified_user] = lambda: AuthenticatedUser(
        id=OWNER_AUTH,
        email="owner@example.test",
        session_id=uuid4(),
        assurance="aal1",
        authentication_methods=frozenset({"password"}),
    )
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    try:
        response = TestClient(app).request(method, path, json=body)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403


def test_unpublish_clears_activation(call, db, scenario):
    _verify_tax(db, scenario["company"])
    call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body())
    call("POST", "/api/provider/profile/publish", as_auth_id=OWNER_AUTH)

    response = call("POST", "/api/provider/profile/unpublish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    assert response.json()["published"] is False
    db.refresh(scenario["company"])
    assert scenario["company"].public_activated_at is None


SERVICE_SHARED = UUID("a1000000-0000-4000-8000-000000000006")


def _add_hidden_service_type(db: Session) -> None:
    db.add(TipoServicio(id=SERVICE_SHARED, name="Carga compartida", slug="carga-compartida"))
    db.commit()


def test_put_profile_rejects_newly_selecting_hidden_service_type_without_writing(call, db, scenario):
    company = scenario["company"]
    _add_hidden_service_type(db)

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        service_type_ids=[str(SERVICE_MOVING), str(SERVICE_SHARED)],
    ))

    assert response.status_code == 422
    assert response.json()["detail"] == "Unknown service type."
    assert _service_ids(db, company) == set()


def test_put_profile_keeps_existing_hidden_link_when_saving_other_changes(call, db, scenario):
    company = scenario["company"]
    _add_hidden_service_type(db)
    db.add(ServicioDisponible(id=uuid4(), profile_id=company.id, service_type_id=SERVICE_SHARED))
    db.commit()

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        name="Transportes Sur",
        service_type_ids=[str(SERVICE_MOVING)],
    ))

    assert response.status_code == 200
    assert _service_ids(db, company) == {SERVICE_MOVING, SERVICE_SHARED}
    assert set(response.json()["service_type_ids"]) == {str(SERVICE_MOVING), str(SERVICE_SHARED)}

    response = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body(
        service_type_ids=[str(SERVICE_MOVING), str(SERVICE_SHARED)],
    ))

    assert response.status_code == 200
    assert _service_ids(db, company) == {SERVICE_MOVING, SERVICE_SHARED}


# Driver verification (odd/tasks/verificacion-conductores-verifik.md, S3)

def test_an_unverified_independent_driver_cannot_publish_a_complete_profile(call, db, scenario):
    _verify_tax(db, scenario["solo"])
    assert call("PUT", "/api/provider/profile", as_auth_id=INDEPENDENT_AUTH, json=_without(_profile_body(), "name")).status_code == 200

    response = call("POST", "/api/provider/profile/publish", as_auth_id=INDEPENDENT_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["driver_verification"]
    db.refresh(scenario["solo"])
    assert scenario["solo"].public_activated_at is None


def test_a_verified_independent_driver_publishes_and_reports_nothing_missing(call, db, scenario):
    _verify_tax(db, scenario["solo"])
    verify_driver(db, scenario["solo"].owner_user_id)
    db.commit()
    call("PUT", "/api/provider/profile", as_auth_id=INDEPENDENT_AUTH, json=_without(_profile_body(), "name"))

    response = call("POST", "/api/provider/profile/publish", as_auth_id=INDEPENDENT_AUTH)

    assert response.status_code == 200
    assert response.json()["missing"] == []


def test_company_publication_does_not_depend_on_driver_verification(call, db, scenario):
    _save_and_publish_company(call, db, scenario)
    db.refresh(scenario["company"])
    assert scenario["company"].public_activated_at is not None


TAX_PATH = "/api/provider/profile/tax-data"


def _tax_body(**overrides):
    return {
        "legal_name": "Transportes Norte SpA",
        "activity_code": "492300",
        "activity_description": "Transporte de carga por carretera",
        "tax_address": "Avenida Test 123",
        "tax_commune_code": COMMUNE_PROVIDENCIA,
        "activity_start_date": "2025-02-01",
        "declares_active_activities": True,
        "boleta_enabled_declared": True,
        **overrides,
    }


@pytest.mark.parametrize("auth_id", [CLIENT_AUTH, COMPANY_DRIVER_AUTH, UNKNOWN_AUTH])
def test_tax_data_is_owner_only(call, scenario, auth_id):
    assert call("GET", TAX_PATH, as_auth_id=auth_id).status_code == 403
    assert call("PUT", TAX_PATH, as_auth_id=auth_id, json=_tax_body()).status_code == 403


@pytest.mark.parametrize(("auth_id", "field", "value", "message"), [
    (OWNER_AUTH, "legal_name", None, "Ingresa la razón social."),
    (INDEPENDENT_AUTH, "legal_name", "No corresponde", "La razón social solo corresponde a empresas."),
    (INDEPENDENT_AUTH, "legal_name", None, "La razón social solo corresponde a empresas."),
    (OWNER_AUTH, "activity_code", "49230x", "Ingresa un código de giro de seis dígitos."),
    (OWNER_AUTH, "activity_description", " ", "Ingresa una descripción del giro de hasta 200 caracteres."),
    (OWNER_AUTH, "tax_address", " ", "Ingresa una dirección tributaria de hasta 200 caracteres."),
    (OWNER_AUTH, "tax_commune_code", "00000", "Selecciona una comuna tributaria válida."),
    (OWNER_AUTH, "activity_start_date", "tomorrow", "Ingresa una fecha de inicio de actividades válida y no futura."),
    (OWNER_AUTH, "declares_active_activities", False, "Debes declarar que tienes inicio de actividades vigente en el SII."),
    (OWNER_AUTH, "declares_active_activities", "true", "Debes declarar que tienes inicio de actividades vigente en el SII."),
])
def test_tax_data_invalid_field_has_spanish_detail_and_does_not_write(call, scenario, auth_id, field, value, message):
    before = call("GET", TAX_PATH, as_auth_id=auth_id).json()
    response = call("PUT", TAX_PATH, as_auth_id=auth_id, json=_tax_body(**{field: value}))
    assert response.status_code == 422
    assert response.json()["detail"] == [{"loc": ["body", field], "msg": message, "type": "value_error"}]
    assert call("GET", TAX_PATH, as_auth_id=auth_id).json() == before


@pytest.mark.parametrize("declaration", [{}, {"boleta_enabled_declared": False},
                                         {"boleta_enabled_declared": "true"}, {"boleta_enabled_declared": 1}])
def test_tax_data_requires_explicit_boleta_declaration(call, scenario, declaration):
    body = _without(_tax_body(), "boleta_enabled_declared") | declaration
    before = call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json()
    response = call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == [{
        "loc": ["body", "boleta_enabled_declared"],
        "msg": "Debes declarar que estás habilitado para emitir boleta electrónica en el SII.",
        "type": "value_error",
    }]
    assert call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json() == before


def test_company_must_supply_legal_name_and_cannot_replace_its_tax_id(call, scenario):
    missing = call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=_without(_tax_body(), "legal_name"))
    assert missing.status_code == 422
    assert missing.json()["detail"][0]["loc"] == ["body", "legal_name"]
    forged = call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=_tax_body(tax_id="11111111-1"))
    assert forged.status_code == 422
    assert call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json()["tax_id"] == "76111222-3"


def test_tax_activity_start_date_cannot_be_in_the_future(call, scenario):
    future = (utc_now().date() + timedelta(days=2)).isoformat()
    response = call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=_tax_body(activity_start_date=future))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "activity_start_date"]
    assert call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json()["status"] is None


def test_tax_data_is_saved_pending_and_edits_reset_the_review(call, db, scenario):
    company = scenario["company"]
    unsent = call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json()
    assert (unsent["legal_name"], unsent["status"], unsent["declares_active_activities"]) == (None, None, False)

    assert (unsent["boleta_enabled_declared"], unsent["boleta_enabled_declared_at"]) == (False, None)

    created = call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=_tax_body())
    assert created.status_code == 200, created.text
    declared_at = created.json()["boleta_enabled_declared_at"]
    db.refresh(company)
    assert company.boleta_enabled_declared is True
    assert declared_at == company.boleta_enabled_declared_at.isoformat() + "Z"
    assert created.json() == _tax_body(
        boleta_enabled_declared_at=declared_at, has_activity_certificate=True, activity_certificate_uploaded_at=None, has_evidence=False, evidence_uploaded_at=None, tax_id="76111222-3", status="pending", rejection_reason=None, reviewed_at=None,
    )
    assert call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json() == created.json()

    for status, reason in [("verified", None), ("rejected", "Motivo anterior")]:
        company.tax_status = status
        company.tax_rejection_reason = reason
        company.tax_reviewed_at = utc_now()
        db.commit()
        edited = call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=_tax_body(tax_address="Otra 456"))
        assert edited.status_code == 200, edited.text
        assert edited.json() == _tax_body(
            boleta_enabled_declared_at=declared_at, has_activity_certificate=True, activity_certificate_uploaded_at=None, has_evidence=False, evidence_uploaded_at=None, tax_address="Otra 456", tax_id="76111222-3", status="pending", rejection_reason=None, reviewed_at=None,
        )
        db.refresh(company)
        assert company.tax_address == "Otra 456"
        assert (company.tax_status, company.tax_rejection_reason, company.tax_reviewed_at) == ("pending", None, None)


def test_changing_only_verified_company_legal_name_resets_review(call, db, scenario):
    body = _tax_body()
    assert call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=body).status_code == 200
    company = scenario["company"]
    company.tax_status = "verified"
    company.tax_reviewed_at = utc_now()
    db.commit()
    previous = call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json()
    assert "tax_verification" not in call("GET", "/api/provider/profile", as_auth_id=OWNER_AUTH).json()["missing"]

    response = call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json={**body, "legal_name": "Razón social corregida"})
    assert response.status_code == 200, response.text
    assert response.json() == {**previous, "legal_name": "Razón social corregida", "status": "pending", "reviewed_at": None}
    assert call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json() == response.json()
    db.refresh(company)
    assert (company.legal_name, company.tax_status, company.tax_reviewed_at) == ("Razón social corregida", "pending", None)
    assert "tax_verification" in call("GET", "/api/provider/profile", as_auth_id=OWNER_AUTH).json()["missing"]


def test_independent_tax_data_uses_owner_identity_and_not_company_data(call, scenario):
    response = call("PUT", TAX_PATH, as_auth_id=INDEPENDENT_AUTH, json=_without(_tax_body(), "legal_name"))
    assert response.status_code == 200, response.text
    assert response.json()["boleta_enabled_declared_at"] is not None
    assert _without(response.json(), "boleta_enabled_declared_at") == _tax_body(
        legal_name="Dana Test", tax_id="11111111-1", status="pending", rejection_reason=None, reviewed_at=None,
        has_activity_certificate=True, activity_certificate_uploaded_at=None, has_evidence=False, evidence_uploaded_at=None,
    )
    assert call("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json()["status"] is None


def test_publication_requires_verified_tax_but_does_not_unpublish_a_legacy_profile(call, db, scenario):
    company = scenario["company"]
    path = "/api/provider/profile/publish"
    _comply(db, company)
    assert call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body()).status_code == 200
    for status in (None, "pending", "rejected"):
        company.tax_status = status
        db.commit()
        result = call("POST", path, as_auth_id=OWNER_AUTH)
        assert result.status_code == 422
        assert result.json()["detail"]["missing"] == ["tax_verification"]
        db.refresh(company)
        assert company.public_activated_at is None

    _verify_tax(db, company)
    assert call("POST", path, as_auth_id=OWNER_AUTH).json()["published"] is True
    db.refresh(company)
    activation = company.public_activated_at
    company.tax_status = None  # A profile already public when the additive migration ran.
    db.commit()
    edited = call("PUT", "/api/provider/profile", as_auth_id=OWNER_AUTH, json=_profile_body())
    assert edited.json()["published"] is True
    assert edited.json()["missing"] == ["tax_verification"]
    assert call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=_tax_body()).status_code == 200
    db.refresh(company)
    assert company.public_activated_at == activation


def test_verified_legacy_tax_data_cannot_publish_until_boleta_declaration_is_reviewed(call, db, scenario):
    company = scenario["company"]
    _comply(db, company)
    company.tax_status = "verified"
    db.commit()
    profile_path = "/api/provider/profile"
    assert call("PUT", profile_path, as_auth_id=OWNER_AUTH, json=_profile_body()).status_code == 200

    def publication_is_blocked(items):
        assert call("GET", profile_path, as_auth_id=OWNER_AUTH).json()["missing"] == items
        publication = call("POST", f"{profile_path}/publish", as_auth_id=OWNER_AUTH)
        assert publication.status_code == 422
        assert publication.json()["detail"]["missing"] == items
        db.refresh(company)
        assert company.public_activated_at is None

    publication_is_blocked(["boleta_enablement"])
    assert call("PUT", TAX_PATH, as_auth_id=OWNER_AUTH, json=_tax_body()).status_code == 200
    publication_is_blocked(["tax_verification"])
    company.tax_status = "verified"
    db.commit()
    assert call("POST", f"{profile_path}/publish", as_auth_id=OWNER_AUTH).json()["published"] is True

    db.refresh(company)
    activation = company.public_activated_at
    company.boleta_enabled_declared = False
    company.boleta_enabled_declared_at = None
    db.commit()
    edited = call("PUT", profile_path, as_auth_id=OWNER_AUTH, json=_profile_body())
    assert edited.json()["published"] is True
    db.refresh(company)
    assert company.public_activated_at == activation


@pytest.mark.parametrize(("caller", "kind"), [(OWNER_AUTH, "company"), (INDEPENDENT_AUTH, "solo")])
def test_tax_submission_requires_activity_certificate(call, db, scenario, caller, kind):
    profile = scenario[kind]
    profile.activity_certificate_key = None
    db.commit()
    body = _tax_body()
    if kind == "solo":
        body.pop("legal_name")
    response = call("PUT", TAX_PATH, as_auth_id=caller, json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"] == "Debes subir el certificado de inicio de actividades."
    assert profile.tax_status is None


def test_verified_tax_without_certificate_blocks_new_publication(call, db, scenario):
    company = scenario["company"]
    _verify_tax(db, company)
    company.activity_certificate_key = None
    db.commit()
    path = "/api/provider/profile"
    assert call("PUT", path, as_auth_id=OWNER_AUTH, json=_profile_body()).json()["missing"] == ["tax_verification"]
    blocked = call("POST", f"{path}/publish", as_auth_id=OWNER_AUTH)
    assert blocked.status_code == 422 and blocked.json()["detail"]["missing"] == ["tax_verification"]
    company.boleta_enabled_declared = False
    db.commit()
    both_missing = call("POST", f"{path}/publish", as_auth_id=OWNER_AUTH)
    assert both_missing.status_code == 422
    assert both_missing.json()["detail"]["missing"] == ["tax_verification", "boleta_enablement"]
    company.public_activated_at = utc_now()
    db.commit()
    assert call("PUT", path, as_auth_id=OWNER_AUTH, json=_profile_body()).json()["published"]
