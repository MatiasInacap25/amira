"""Provider contract acceptance, insurance policies, their admin review, and the publishing rule that depends on them."""

from dataclasses import replace
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api import provider_contract
from amira_api.admin.badges import pending_badges
from amira_api.admin.review import review_action, review_detail
from amira_api.auth import AuthenticatedUser, get_current_user
from amira_api.clock import utc_now
from amira_api.db import get_db_session
from amira_api.evidence_storage import EvidenceStorageError
from amira_api.main import app
from amira_api.models import AceptacionContrato, AdminAuditLog, Perfil, PolizaSeguro
from amira_api.provider_compliance_routes import get_insurance_policy_storage_resolver
from amira_api.provider_contract import CURRENT_CONTRACT
from amira_api.provider_insurance import SANTIAGO
from amira_api.settings import Settings, get_settings
from test_provider_profile_routes import (  # noqa: F401
    CLIENT_AUTH,
    COMPANY_DRIVER_AUTH,
    INDEPENDENT_AUTH,
    OWNER_AUTH,
    SERVICE_MOVING,
    UNKNOWN_AUTH,
    _profile_body,
    db,
    scenario,
)

ADMIN_ID = UUID("7c2f4a10-5d1e-4b8a-9f3c-0000000000aa")
PDF = b"%PDF-1.4\n" + b"0" * 64
HTML = b"<html><script>alert(1)</script></html>"
SIGNED_BASE = "https://storage.example.test"
PROFILE = "/api/provider/profile"


class FakePolicyStorage:
    def __init__(self) -> None:
        self.fail_upload = False
        self.uploads: dict[str, tuple[bytes, str]] = {}
        self.deleted: list[str] = []
        self.signed: list[tuple[str, int]] = []

    def upload(self, key: str, content: bytes, content_type: str) -> None:
        if self.fail_upload:
            raise EvidenceStorageError("storage unavailable")
        self.uploads[key] = (content, content_type)

    def delete(self, key: str) -> None:
        self.deleted.append(key)

    def create_signed_url(self, key: str, expires_in: int) -> str:
        self.signed.append((key, expires_in))
        return f"{SIGNED_BASE}/{key}?token=signed"


def today():
    return utc_now().astimezone(SANTIAGO).date()


@pytest.fixture
def storage() -> FakePolicyStorage:
    return FakePolicyStorage()


class Api:
    def __init__(self, client: TestClient) -> None:
        self.client = client

    def request(self, method: str, path: str, *, as_auth_id: UUID, **kwargs):
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=as_auth_id, email="caller@example.test", session_id=uuid4(), assurance="aal2",
            authentication_methods=frozenset({"password", "phone"}),
        )
        return self.client.request(method, path, **kwargs)

    def upload(self, *, as_auth_id: UUID = OWNER_AUTH, pdf: bytes = PDF, **fields):
        data = {
            "insurer": "Seguros Andes", "policy_number": "POL-123", "coverage_type": "carga",
            "insured_amount": "50000000", "valid_from": str(today() - timedelta(days=10)),
            "valid_to": str(today() + timedelta(days=200)), **fields,
        }
        data = {key: value for key, value in data.items() if value is not None}
        return self.request("POST", f"{PROFILE}/insurance-policies", as_auth_id=as_auth_id, data=data,
                            files={"pdf": ("poliza.pdf", pdf, "application/pdf")})


@pytest.fixture
def api(db: Session, storage: FakePolicyStorage):
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_insurance_policy_storage_resolver] = lambda: (lambda: storage)
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, insurance_policy_max_bytes=1024)
    yield Api(TestClient(app))
    for dependency in (get_db_session, get_insurance_policy_storage_resolver, get_settings, get_current_user):
        app.dependency_overrides.pop(dependency, None)


def _policy(db: Session, profile: Perfil, *, status="approved", valid_from=None, valid_to=None) -> PolizaSeguro:
    row = PolizaSeguro(
        id=uuid4(), profile_id=profile.id, insurer="Seguros Andes", policy_number="POL-1", coverage_type="carga",
        insured_amount=1_000_000, valid_from=valid_from or today() - timedelta(days=10),
        valid_to=valid_to or today() + timedelta(days=200), pdf_storage_key=f"insurance-policies/{profile.id}/x.pdf",
        status=status,
    )
    db.add(row)
    db.commit()
    return row


def _accept(db: Session, profile: Perfil, version: str | None = None) -> None:
    db.add(AceptacionContrato(
        id=uuid4(), profile_id=profile.id, accepted_by_user_id=profile.owner_user_id,
        contract_version=version or CURRENT_CONTRACT.version, accepted_at=utc_now(),
    ))
    db.commit()


def _ready_profile(api: Api, db: Session, profile: Perfil) -> None:
    profile.activity_certificate_key = f"activity-certificates/{profile.id}/fixture.pdf"
    profile.tax_status = "verified"
    profile.boleta_enabled_declared = True
    profile.boleta_enabled_declared_at = utc_now()
    db.commit()
    assert api.request("PUT", PROFILE, as_auth_id=OWNER_AUTH, json=_profile_body()).status_code == 200


def _missing(api: Api) -> list[str]:
    return api.request("GET", PROFILE, as_auth_id=OWNER_AUTH).json()["missing"]


# --- contract -------------------------------------------------------------------------------------------------------

def test_get_contract_returns_current_text_and_not_accepted_state(api, scenario):
    response = api.request("GET", f"{PROFILE}/contract", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == CURRENT_CONTRACT.version
    assert body["title"] == CURRENT_CONTRACT.title
    assert "Borrador para la demo, no revisado por un abogado." in body["notice"]
    assert "15 %" in body["body"] and "IVA incluido" in body["body"]
    assert body["accepted"] is False and body["accepted_at"] is None


def test_accept_contract_stores_version_ip_and_user_agent(api, db, scenario):
    response = api.request(
        "POST", f"{PROFILE}/contract/accept", as_auth_id=OWNER_AUTH, json={"version": CURRENT_CONTRACT.version},
        headers={"x-forwarded-for": "203.0.113.9, 10.0.0.1", "user-agent": "Mozilla/5.0 Test"},
    )

    assert response.status_code == 200
    assert response.json()["accepted"] is True and response.json()["accepted_at"] is not None
    row = db.scalars(select(AceptacionContrato)).one()
    assert row.profile_id == scenario["company"].id
    assert row.accepted_by_user_id == scenario["company"].owner_user_id
    assert (row.contract_version, row.ip, row.user_agent) == (CURRENT_CONTRACT.version, "203.0.113.9", "Mozilla/5.0 Test")


def test_accept_contract_rejects_a_stale_version_with_409_and_stores_nothing(api, db, scenario):
    response = api.request("POST", f"{PROFILE}/contract/accept", as_auth_id=OWNER_AUTH, json={"version": "2020-01-01"})

    assert response.status_code == 409
    assert db.scalars(select(AceptacionContrato)).all() == []


def test_accept_contract_is_idempotent_for_the_same_version(api, db, scenario):
    first = api.request("POST", f"{PROFILE}/contract/accept", as_auth_id=OWNER_AUTH, json={"version": CURRENT_CONTRACT.version})
    second = api.request("POST", f"{PROFILE}/contract/accept", as_auth_id=OWNER_AUTH, json={"version": CURRENT_CONTRACT.version})

    assert first.status_code == second.status_code == 200
    assert second.json()["accepted_at"] == first.json()["accepted_at"]
    assert len(db.scalars(select(AceptacionContrato)).all()) == 1


@pytest.mark.parametrize("auth_id", [CLIENT_AUTH, COMPANY_DRIVER_AUTH, UNKNOWN_AUTH])
@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/contract"), ("POST", "/contract/accept"), ("GET", "/insurance-policies"),
    ("GET", f"/insurance-policies/{uuid4()}/pdf-url"),
])
def test_contract_and_policy_routes_are_owner_only(api, scenario, auth_id, method, path):
    kwargs = {"json": {"version": CURRENT_CONTRACT.version}} if method == "POST" else {}
    assert api.request(method, f"{PROFILE}{path}", as_auth_id=auth_id, **kwargs).status_code == 403
    assert api.upload(as_auth_id=auth_id).status_code == 403


# --- insurance policies ---------------------------------------------------------------------------------------------

def test_create_policy_is_pending_and_stores_the_pdf_privately(api, db, storage, scenario):
    response = api.upload()

    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["insurer"], body["coverage_type"], body["insured_amount"]) == (
        "pending", "Seguros Andes", "carga", 50000000)
    row = db.scalars(select(PolizaSeguro)).one()
    assert row.profile_id == scenario["company"].id and row.status == "pending"
    assert row.pdf_storage_key == f"insurance-policies/{row.profile_id}/{row.id}.pdf"
    assert storage.uploads[row.pdf_storage_key] == (PDF, "application/pdf")
    assert "pdf_storage_key" not in body


@pytest.mark.parametrize(("fields", "status"), [
    ({"valid_to": "2020-01-01", "valid_from": "2020-01-01"}, 422),
    ({"valid_to": str(today() - timedelta(days=400))}, 422),
    ({"insured_amount": "0"}, 422),
    ({"insured_amount": "-5"}, 422),
    ({"coverage_type": "vida"}, 422),
    ({"insurer": "   "}, 422),
    ({"policy_number": None}, 422),
])
def test_create_policy_validates_fields_without_storing_anything(api, db, storage, scenario, fields, status):
    response = api.upload(**fields)

    assert response.status_code == status
    assert db.scalars(select(PolizaSeguro)).all() == [] and storage.uploads == {}


def test_create_policy_rejects_a_file_that_is_not_a_pdf(api, db, storage, scenario):
    response = api.upload(pdf=HTML)

    assert response.status_code == 415
    assert db.scalars(select(PolizaSeguro)).all() == [] and storage.uploads == {}


def test_create_policy_rejects_an_oversized_pdf(api, db, storage, scenario):
    response = api.upload(pdf=PDF + b"0" * 2000)

    assert response.status_code == 413
    assert db.scalars(select(PolizaSeguro)).all() == [] and storage.uploads == {}


def test_create_policy_storage_failure_leaves_no_row(api, db, storage, scenario):
    storage.fail_upload = True

    response = api.upload()

    assert response.status_code == 502
    assert db.scalars(select(PolizaSeguro)).all() == []


def test_list_policies_returns_only_the_callers_and_the_expiry_warning(api, db, scenario):
    mine = _policy(db, scenario["company"], valid_to=today() + timedelta(days=20))
    _policy(db, scenario["solo"])

    response = api.request("GET", f"{PROFILE}/insurance-policies", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["policies"]] == [str(mine.id)]
    assert body["policies"][0]["counts"] is True and body["policies"][0]["expired"] is False
    assert body["expires_in_days"] == 20


def test_list_policies_has_no_warning_when_expiry_is_far_and_marks_expired_policies(api, db, scenario):
    company = scenario["company"]
    _policy(db, company, valid_to=today() + timedelta(days=31))
    assert api.request("GET", f"{PROFILE}/insurance-policies", as_auth_id=OWNER_AUTH).json()["expires_in_days"] is None

    db.query(PolizaSeguro).delete()
    db.commit()
    _policy(db, company, valid_from=today() - timedelta(days=100), valid_to=today() - timedelta(days=1))
    body = api.request("GET", f"{PROFILE}/insurance-policies", as_auth_id=OWNER_AUTH).json()
    assert body["policies"][0]["expired"] is True and body["policies"][0]["counts"] is False
    assert body["expires_in_days"] is None


def test_policy_pdf_url_is_short_lived_for_the_owner_and_404_for_another_profile(api, db, storage, scenario):
    mine = _policy(db, scenario["company"])
    other = _policy(db, scenario["solo"])

    response = api.request("GET", f"{PROFILE}/insurance-policies/{mine.id}/pdf-url", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    assert response.json()["url"] == f"{SIGNED_BASE}/{mine.pdf_storage_key}?token=signed"
    assert storage.signed == [(mine.pdf_storage_key, 300)]
    assert api.request("GET", f"{PROFILE}/insurance-policies/{other.id}/pdf-url", as_auth_id=OWNER_AUTH).status_code == 404


# --- admin review ---------------------------------------------------------------------------------------------------

@pytest.fixture
def audit_table(db):
    AdminAuditLog.__table__.create(db.get_bind())


def test_admin_approves_a_pending_policy_with_an_audit_entry(db, scenario, audit_table):
    policy = _policy(db, scenario["company"], status="pending")

    review_action(db, "insurance-policies", policy.id, ADMIN_ID, "approve", None)

    db.refresh(policy)
    assert policy.status == "approved" and policy.reviewed_by == ADMIN_ID and policy.reviewed_at is not None
    audit = db.scalars(select(AdminAuditLog)).one()
    assert (audit.action, audit.entity_type, audit.entity_id) == ("insurance_policy.approve", "insurance_policy", str(policy.id))
    with pytest.raises(HTTPException) as repeated:
        review_action(db, "insurance-policies", policy.id, ADMIN_ID, "approve", None)
    assert repeated.value.status_code == 409


def test_admin_rejects_with_a_reason_of_1_to_500_characters(db, scenario, audit_table):
    policy = _policy(db, scenario["company"], status="pending")
    for reason in (None, "   ", "x" * 501):
        with pytest.raises(HTTPException) as invalid:
            review_action(db, "insurance-policies", policy.id, ADMIN_ID, "reject", reason)
        assert invalid.value.status_code == 422

    review_action(db, "insurance-policies", policy.id, ADMIN_ID, "reject", "Ilegible")

    db.refresh(policy)
    assert (policy.status, policy.rejection_reason) == ("rejected", "Ilegible")
    assert db.scalars(select(AdminAuditLog.action)).one() == "insurance_policy.reject"


def test_admin_detail_signs_the_policy_pdf_and_listing_filters_by_status(db, storage, scenario):
    from amira_api.admin.listing import ListFilters, listed
    from amira_api.admin.review import QUERIES

    pending = _policy(db, scenario["company"], status="pending")
    _policy(db, scenario["solo"], status="approved")

    detail = review_detail(db, "insurance-policies", pending.id, Settings(_env_file=None),
                           lambda: None, lambda: None, lambda: storage)
    assert detail["pdf_url"] == f"{SIGNED_BASE}/{pending.pdf_storage_key}?token=signed"
    assert detail["provider"] == scenario["company"].name
    rows = listed(db, QUERIES["insurance-policies"](db, ListFilters(status="pending")), ListFilters(status="pending"))
    assert [row["id"] for row in rows["items"]] == [pending.id]


def test_badge_counts_pending_policies(db, scenario):
    from amira_api.models import CuentaDesembolso, Desembolso, Reclamo, Servicio

    for model in (CuentaDesembolso, Desembolso, Reclamo, Servicio):
        model.__table__.create(db.get_bind())
    _policy(db, scenario["company"], status="pending")
    _policy(db, scenario["solo"], status="approved")

    assert pending_badges(db)["polizas"] == 1


# --- publishing rule ------------------------------------------------------------------------------------------------

def test_publish_is_blocked_without_the_contract_and_without_a_counting_policy(api, db, scenario):
    _ready_profile(api, db, scenario["company"])

    response = api.request("POST", f"{PROFILE}/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["contract", "insurance"]
    assert _missing(api) == ["contract", "insurance"]


@pytest.mark.parametrize("policy", [
    {"status": "pending"},
    {"status": "rejected"},
    {"status": "approved", "valid_from": today() - timedelta(days=100), "valid_to": today() - timedelta(days=1)},
    {"status": "approved", "valid_from": today() + timedelta(days=1), "valid_to": today() + timedelta(days=100)},
])
def test_publish_is_blocked_when_the_policy_does_not_count(api, db, scenario, policy):
    _ready_profile(api, db, scenario["company"])
    _accept(db, scenario["company"])
    _policy(db, scenario["company"], **policy)

    response = api.request("POST", f"{PROFILE}/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["insurance"]


def test_publish_is_allowed_with_the_current_contract_and_a_counting_policy(api, db, scenario):
    _ready_profile(api, db, scenario["company"])
    _accept(db, scenario["company"])
    _policy(db, scenario["company"])

    response = api.request("POST", f"{PROFILE}/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    assert response.json()["published"] is True and response.json()["missing"] == []


def test_a_new_contract_version_requires_re_acceptance_to_publish(api, db, scenario, monkeypatch):
    _ready_profile(api, db, scenario["company"])
    _accept(db, scenario["company"])
    _policy(db, scenario["company"])
    monkeypatch.setattr(provider_contract, "CURRENT_CONTRACT", replace(CURRENT_CONTRACT, version="2099-01-01"))

    response = api.request("POST", f"{PROFILE}/publish", as_auth_id=OWNER_AUTH)

    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == ["contract"]
    accepted = api.request("POST", f"{PROFILE}/contract/accept", as_auth_id=OWNER_AUTH, json={"version": "2099-01-01"})
    assert accepted.status_code == 200
    assert api.request("POST", f"{PROFILE}/publish", as_auth_id=OWNER_AUTH).status_code == 200


def test_already_published_profiles_stay_published_when_the_contract_or_policy_stops_counting(
    api, db, scenario, monkeypatch,
):
    company = scenario["company"]
    _ready_profile(api, db, company)
    _accept(db, company)
    policy = _policy(db, company)
    assert api.request("POST", f"{PROFILE}/publish", as_auth_id=OWNER_AUTH).status_code == 200
    monkeypatch.setattr(provider_contract, "CURRENT_CONTRACT", replace(CURRENT_CONTRACT, version="2099-01-01"))
    policy.valid_to = today() - timedelta(days=1)
    policy.valid_from = today() - timedelta(days=100)
    db.commit()

    saved = api.request("PUT", PROFILE, as_auth_id=OWNER_AUTH, json=_profile_body(description="Nueva descripción"))

    assert saved.status_code == 200
    assert saved.json()["published"] is True and saved.json()["missing"] == ["contract", "insurance"]
    db.refresh(company)
    assert company.public_activated_at is not None


def test_admin_provider_detail_shows_contract_acceptance_and_counting_policy(db, scenario):
    from amira_api.admin.people import _compliance

    company = scenario["company"]
    assert _compliance(db, company.id) == {"contract": None, "policy": None}
    _accept(db, company)
    policy = _policy(db, company)

    result = _compliance(db, company.id)

    assert result["contract"]["version"] == CURRENT_CONTRACT.version and result["contract"]["current"] is True
    assert result["policy"]["id"] == policy.id
