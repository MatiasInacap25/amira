"""Provider payout account (simulated) over an in-memory database.

Only the owner of a provider ``Perfil`` may register the account that receives payouts. The first account of a profile
is active at once when its holder RUT matches the profile RUT; any later change waits for admin approval.
"""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from amira_api.admin.review import review_action
from amira_api.auth import AuthenticatedUser, get_current_user
from amira_api.db import get_db_session
from amira_api.main import app
from amira_api.models import AdminAuditLog, Base, CuentaDesembolso, Perfil, RolPerfil, RolUsuario, Usuario
from chat_support import _register_btrim

CLIENT_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000001")
OWNER_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000002")
COMPANY_DRIVER_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000003")
INDEPENDENT_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000004")
UNKNOWN_AUTH = UUID("7c2f4a10-5d1e-4b8a-9f3c-000000000005")
ADMIN_ID = UUID("123e4567-e89b-12d3-a456-426614174000")

PATH = "/api/provider/profile/payout-account"
COMPANY_RUT = "76111222-8"
SOLO_RUT = "11111111-1"
OTHER_RUT = "12345678-5"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _register_btrim)
    tables = ("Rol_Usuario", "Usuario", "Rol_Perfil", "Perfil", "Cuenta_Desembolso", "admin_audit_log")
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[name] for name in tables])
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def call(db):
    app.dependency_overrides[get_db_session] = lambda: db
    client = TestClient(app)

    def request(method: str, path: str, *, as_auth_id: UUID, json: dict | None = None):
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=as_auth_id, email="caller@example.test", session_id=uuid4(), assurance="aal2",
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
    independent.national_id = SOLO_RUT
    company = Perfil(id=uuid4(), owner_user_id=owner.id, name="Transportes Norte", kind="company",
                     company_tax_id=COMPANY_RUT, role_id=profile_roles["company"].id)
    solo = Perfil(id=uuid4(), owner_user_id=independent.id, name="Dana Fletes", kind="independent_driver",
                  role_id=profile_roles["independent_driver"].id)
    db.add_all([company, solo])
    db.commit()
    return {"company": company, "solo": solo}


def _body(**overrides) -> dict:
    return {
        "bank": "Banco de Chile", "account_type": "corriente", "account_number": "001234567890",
        "holder_rut": COMPANY_RUT, **overrides,
    }


def _rows(db: Session, profile: Perfil) -> list[CuentaDesembolso]:
    db.expire_all()
    return list(db.scalars(select(CuentaDesembolso).where(CuentaDesembolso.profile_id == profile.id)
                           .order_by(CuentaDesembolso.created_at, CuentaDesembolso.id)))


@pytest.mark.parametrize("auth_id", [CLIENT_AUTH, COMPANY_DRIVER_AUTH, UNKNOWN_AUTH])
def test_payout_account_is_owner_only(call, db, scenario, auth_id):
    assert call("GET", PATH, as_auth_id=auth_id).status_code == 403
    assert call("PUT", PATH, as_auth_id=auth_id, json=_body()).status_code == 403
    assert db.scalar(select(CuentaDesembolso.id)) is None


def test_no_account_returns_an_empty_view_with_the_profile_rut_and_bank_list(call, scenario):
    response = call("GET", PATH, as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["account"] is None
    assert body["active_account"] is None
    assert body["profile_rut"] == COMPANY_RUT
    assert "Banco de Chile" in body["banks"]


def test_first_account_with_the_profile_rut_is_active_and_enabled(call, db, scenario):
    response = call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(holder_rut="76.111.222-8"))

    assert response.status_code == 200, response.text
    account = response.json()["account"]
    assert (account["status"], account["payouts_enabled"], account["holder_rut"]) == ("active", True, COMPANY_RUT)
    row, = _rows(db, scenario["company"])
    assert (row.registration_status, row.payouts_enabled, row.provider) == ("active", True, "simulated")
    assert row.provider_account_id
    assert row.bank_name == "Banco de Chile"


def test_independent_driver_uses_the_owner_national_id_as_profile_rut(call, db, scenario):
    response = call("PUT", PATH, as_auth_id=INDEPENDENT_AUTH, json=_body(holder_rut=SOLO_RUT))

    assert response.status_code == 200, response.text
    assert response.json()["account"]["status"] == "active"
    assert call("GET", PATH, as_auth_id=INDEPENDENT_AUTH).json()["profile_rut"] == SOLO_RUT


def test_first_account_with_a_different_rut_is_pending(call, db, scenario):
    response = call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(holder_rut=OTHER_RUT))

    assert response.status_code == 200, response.text
    assert (response.json()["account"]["status"], response.json()["account"]["payouts_enabled"]) == ("pending", False)
    row, = _rows(db, scenario["company"])
    assert (row.registration_status, row.payouts_enabled) == ("pending", False)


def test_a_second_account_is_pending_and_the_first_stays_active(call, db, scenario):
    first = call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body()).json()["account"]

    response = call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(bank="Banco Estado", account_number="9876543210"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["account"]["status"] == "pending"
    assert body["account"]["payouts_enabled"] is False
    assert body["active_account"]["bank"] == first["bank"]
    assert body["active_account"]["status"] == "active"
    statuses = [(row.bank_name, row.registration_status, row.payouts_enabled) for row in _rows(db, scenario["company"])]
    assert statuses == [("Banco de Chile", "active", True), ("Banco Estado", "pending", False)]


def test_resubmitting_replaces_the_pending_account(call, db, scenario):
    call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body())
    call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(bank="Banco Estado", account_number="1111"))
    response = call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(bank="Scotiabank", account_number="2222"))

    assert response.status_code == 200, response.text
    assert response.json()["account"]["bank"] == "Scotiabank"
    statuses = sorted((row.bank_name, row.registration_status) for row in _rows(db, scenario["company"]))
    assert statuses == [("Banco Estado", "replaced"), ("Banco de Chile", "active"), ("Scotiabank", "pending")]
    assert len({row.provider_account_id for row in _rows(db, scenario["company"])}) == 3


def test_get_masks_the_account_number(call, scenario):
    call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(account_number="001234567890"))

    response = call("GET", PATH, as_auth_id=OWNER_AUTH)

    assert response.json()["account"]["account_number_masked"] == "****7890"
    assert "001234567890" not in response.text
    assert "001234567890" not in call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(account_number="001234567890")).text


@pytest.mark.parametrize(("field", "value"), [
    ("holder_rut", "12345678-9"),
    ("holder_rut", "abc"),
    ("bank", "Banco Inventado"),
    ("account_type", "ahorros"),
    ("account_number", "123"),
    ("account_number", "1" * 21),
    ("account_number", "12ab34"),
])
def test_invalid_fields_are_rejected_without_writing(call, db, scenario, field, value):
    response = call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(**{field: value}))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    assert value not in response.text
    assert db.scalar(select(CuentaDesembolso.id)) is None


def test_extra_and_missing_fields_are_rejected(call, db, scenario):
    assert call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(provider="evil")).status_code == 422
    body = _body()
    del body["bank"]
    assert call("PUT", PATH, as_auth_id=OWNER_AUTH, json=body).status_code == 422
    assert db.scalar(select(CuentaDesembolso.id)) is None


def test_admin_approval_disables_the_previous_active_account_and_audits(call, db, scenario):
    company = scenario["company"]
    call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body())
    call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(bank="Banco Estado", account_number="9876543210"))
    old, new = sorted(_rows(db, company), key=lambda row: row.bank_name != "Banco de Chile" and 1 or 0)

    review_action(db, "bank-accounts", new.id, ADMIN_ID, "approve", None)

    db.expire_all()
    assert (new.registration_status, new.payouts_enabled) == ("active", True)
    assert (old.registration_status, old.payouts_enabled) == ("disabled", False)
    actions = sorted((log.action, log.entity_id) for log in db.scalars(select(AdminAuditLog)))
    assert actions == sorted([("bank_account.approve", str(new.id)), ("bank_account.disable", str(old.id))])
    body = call("GET", PATH, as_auth_id=OWNER_AUTH).json()
    assert body["account"]["status"] == "active"
    assert body["active_account"] is None or body["active_account"]["bank"] == "Banco Estado"


def test_admin_reject_and_disable_still_work_and_touch_nothing_else(call, db, scenario):
    company = scenario["company"]
    call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body())
    call("PUT", PATH, as_auth_id=OWNER_AUTH, json=_body(bank="Banco Estado", account_number="9876543210"))
    old, new = sorted(_rows(db, company), key=lambda row: row.bank_name != "Banco de Chile" and 1 or 0)

    review_action(db, "bank-accounts", new.id, ADMIN_ID, "reject", "Datos inconsistentes")
    db.expire_all()
    assert (new.registration_status, new.payouts_enabled) == ("rejected", False)
    assert (old.registration_status, old.payouts_enabled) == ("active", True)

    review_action(db, "bank-accounts", old.id, ADMIN_ID, "disable", "Cuenta cerrada")
    db.expire_all()
    assert (old.registration_status, old.payouts_enabled) == ("disabled", False)
