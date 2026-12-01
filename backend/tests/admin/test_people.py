from uuid import UUID

import pytest
from claim_support import db  # noqa: F401
from test_provider_service_actions import fleet  # noqa: F401
from test_auth import USER_ID
from fastapi import HTTPException
from sqlalchemy import select

from amira_api.models import AdminAuditLog, Perfil, Usuario


def test_blocked_user_is_denied_without_deleting_account(db, fleet):
    from amira_api.admin.people import moderate
    from amira_api.auth import ensure_account_not_blocked

    AdminAuditLog.__table__.create(db.get_bind())
    user = db.scalar(select(Usuario).where(Usuario.id == fleet.service_a.form.customer_id))
    moderate(db, UUID(USER_ID), "customers", user.id, "block", "Suspended by moderation.")
    with pytest.raises(HTTPException) as denied:
        ensure_account_not_blocked(db, user.auth_user_id)
    assert denied.value.status_code == 403
    assert denied.value.detail == "Tu cuenta está bloqueada. Contacta a soporte."
    assert db.get(Usuario, user.id) is not None
    assert db.scalar(select(AdminAuditLog.action)) == "customer.block"
    with pytest.raises(HTTPException) as conflict:
        moderate(db, UUID(USER_ID), "customers", user.id, "block", "Repeated block attempt.")
    assert conflict.value.status_code == 409


def test_provider_suspension_preserves_existing_services(db, fleet):
    from amira_api.admin.people import moderate
    from amira_api.moderation import require_unsuspended_provider

    AdminAuditLog.__table__.create(db.get_bind())
    profile = db.get(Perfil, fleet.service_a.profile_id)
    previous = fleet.service_a.status
    moderate(db, UUID(USER_ID), "providers", profile.id, "suspend", "Suspension for moderation.")
    with pytest.raises(HTTPException) as denied:
        require_unsuspended_provider(db, profile.id)
    assert denied.value.status_code == 409
    assert denied.value.detail == "El perfil está suspendido."
    assert fleet.service_a.status == previous


def test_blocked_allowlisted_subject_can_reach_only_admin_routes(db, fleet):
    from fastapi.testclient import TestClient

    from amira_api.auth import AuthenticatedUser, get_verified_user
    from amira_api.clock import utc_now
    from amira_api.db import get_db_session
    from amira_api.main import app
    from amira_api.settings import Settings, get_settings

    user = db.get(Usuario, fleet.service_a.form.customer_id)
    user.blocked_at = utc_now()
    db.commit()
    identity = AuthenticatedUser(user.auth_user_id, user.email, UUID(USER_ID), "aal2", frozenset())
    app.dependency_overrides.update({
        get_verified_user: lambda: identity,
        get_db_session: lambda: db,
        get_settings: lambda: Settings(admin_user_ids={identity.id}),
    })
    try:
        with TestClient(app) as client:
            account = client.get("/api/account/me")
            assert account.status_code == 403
            assert account.json()["detail"] == "Tu cuenta está bloqueada. Contacta a soporte."
            admin = client.get("/api/admin/me")
            assert admin.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_customer_filter_and_contact_edit_preserve_identity(db, fleet):
    from amira_api.admin.listing import ListFilters, listed
    from amira_api.models import Reembolso
    from amira_api.admin.people import customers, detail, moderate

    AdminAuditLog.__table__.create(db.get_bind())
    Reembolso.__table__.create(db.get_bind())
    account = db.get(Usuario, fleet.service_a.form.customer_id)
    original_email = account.email
    params = ListFilters(q=original_email)
    page = listed(db, customers(params), params)
    assert [row["id"] for row in page["items"]] == [account.id]
    with pytest.raises(HTTPException, match="Acción o campos"):
        moderate(db, UUID(USER_ID), "customers", account.id, "edit", None, {"email": "different@example.test"})
    moderate(db, UUID(USER_ID), "customers", account.id, "edit", None, {"first_name": "Edited"})
    assert detail(db, "customers", account.id)["email"] == original_email
    assert db.scalar(select(AdminAuditLog.action)) == "customer.edit"


def test_provider_detail_exposes_related_records_and_open_count(db, fleet):
    from amira_api.admin.people import detail
    from amira_api.models import ServicioDisponible

    ServicioDisponible.__table__.create(db.get_bind())
    row = detail(db, "providers", fleet.service_a.profile_id)
    assert row["open_services"] >= 1
    assert row["driver_list"]
    assert row["vehicle_list"]
    assert row["rating_list"] == []


@pytest.fixture
def tax_admin(db, fleet):
    from fastapi.testclient import TestClient

    from amira_api.auth import AuthenticatedUser, get_verified_user
    from amira_api.db import get_db_session
    from amira_api.main import app
    from amira_api.models import ServicioDisponible
    from amira_api.settings import Settings, get_settings

    AdminAuditLog.__table__.create(db.get_bind())
    ServicioDisponible.__table__.create(db.get_bind())
    auth = AuthenticatedUser(UUID(USER_ID), "reviewer@example.test", UUID(USER_ID), "aal2", frozenset())
    settings = Settings(_env_file=None, admin_user_ids={auth.id})
    app.dependency_overrides.update({
        get_verified_user: lambda: auth, get_db_session: lambda: db, get_settings: lambda: settings,
    })
    try:
        with TestClient(app) as client:
            yield client, settings
    finally:
        app.dependency_overrides.clear()


def _tax_submission(profile):
    from datetime import date, datetime, timezone

    profile.legal_name = "Razón social de prueba"
    profile.activity_code = "492300"
    profile.activity_description = "Carga terrestre"
    profile.tax_address = "Calle Privada 10"
    profile.tax_commune_code = "13101"
    profile.activity_start_date = date(2020, 1, 2)
    profile.tax_status = "pending"
    profile.activity_certificate_key = f"activity-certificates/{profile.id}/fixture.pdf"
    profile.boleta_enabled_declared = True
    profile.boleta_enabled_declared_at = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


ADMIN_PROVIDER_PATH = "/api/admin/people/providers"


def test_tax_provider_list_filter_and_detail_keep_private_fields_out_of_list_and_csv(tax_admin, db, fleet):
    from amira_api.clock import utc_now
    from amira_api.models import Commune, Region

    client, _ = tax_admin
    profile = db.get(Perfil, fleet.service_a.profile_id)
    key = str(profile.id)
    profile.public_activated_at = utc_now()
    db.commit()

    def listed_status(status):
        response = client.get(ADMIN_PROVIDER_PATH, params={"tax_status": status})
        assert response.status_code == 200
        return {item["id"]: item for item in response.json()["items"]}

    assert listed_status("pending")[key]["tax_review_pending"] is False
    assert key not in listed_status("not_submitted")
    profile.public_activated_at = None
    db.commit()
    assert listed_status("not_submitted")[key]["tax_status"] == "not_submitted"

    db.add(Region(code="13", name="Región Metropolitana", order=13))
    db.flush()
    db.add(Commune(code="13144", region_code="13", name="Comuna tributaria"))
    db.flush()
    _tax_submission(profile)
    profile.tax_commune_code = "13144"
    db.commit()
    actual = listed_status("pending")[key]
    assert actual["tax_status"] == "pending" and actual["tax_review_pending"] is True
    assert not {"tax_data", "tax_address", "legal_name"}.intersection(actual)
    assert key not in listed_status("verified")
    assert key not in listed_status("rejected")
    csv = client.get(f"{ADMIN_PROVIDER_PATH}/export.csv", params={"tax_status": "pending"})
    assert csv.status_code == 200
    assert "tax_status" in csv.text
    assert "tax_review_pending" not in csv.text
    assert "Calle Privada 10" not in csv.text

    detail = client.get(f"{ADMIN_PROVIDER_PATH}/{key}")
    assert detail.status_code == 200
    assert detail.json()["tax_data"]["legal_name"] == "Razón social de prueba"
    assert detail.json()["tax_data"]["activity_code"] == "492300"
    assert detail.json()["tax_data"]["tax_address"] == "Calle Privada 10"
    assert detail.json()["tax_data"]["commune_name"] == "Comuna tributaria"
    assert detail.json()["tax_data"]["region_name"] == "Región Metropolitana"
    assert detail.json()["tax_data"]["boleta_enabled_declared"] is True
    assert detail.json()["tax_data"]["boleta_enabled_declared_at"] == "2026-11-30T12:00:00Z"


@pytest.mark.parametrize(("action", "payload", "expected_status", "expected_reason"), [
    ("approve_tax_data", {}, "verified", None),
    ("reject_tax_data", {"reason": " X "}, "rejected", "X"),
    ("reject_tax_data", {"reason": "X" * 500}, "rejected", "X" * 500),
])
def test_admin_reviews_submitted_tax_data_and_audits_only_the_review_fields(
    tax_admin, db, fleet, action, payload, expected_status, expected_reason,
):
    from amira_api.clock import utc_now

    client, _ = tax_admin
    profile = db.get(Perfil, fleet.service_a.profile_id)
    _tax_submission(profile)
    profile.public_activated_at = utc_now()
    db.commit()
    activation = profile.public_activated_at
    target = f"{ADMIN_PROVIDER_PATH}/{profile.id}/{action}"
    response = client.post(target, json=payload)
    assert response.status_code == 200, response.text
    db.refresh(profile)
    assert (profile.tax_status, profile.tax_rejection_reason) == (expected_status, expected_reason)
    assert profile.public_activated_at == activation
    assert profile.tax_reviewed_at is not None

    audit = db.scalars(select(AdminAuditLog)).one()
    assert (audit.action, audit.entity_type, audit.entity_id, audit.admin_user_id, audit.reason) == (
        f"provider.{action}", "provider", str(profile.id), UUID(USER_ID), expected_reason,
    )
    assert audit.before == {"tax_status": "pending", "tax_rejection_reason": None, "tax_reviewed_at": None}
    assert audit.after["tax_status"] == expected_status
    assert audit.after["tax_rejection_reason"] == expected_reason
    assert audit.after["tax_reviewed_at"]
    assert set(audit.after) == set(audit.before)
    filtered = client.get(ADMIN_PROVIDER_PATH, params={"tax_status": expected_status})
    assert [row["id"] for row in filtered.json()["items"]] == [str(profile.id)]
    assert client.post(target, json=payload).status_code == 409
    assert len(db.scalars(select(AdminAuditLog)).all()) == 1


@pytest.mark.parametrize("reason", [None, " ", "X" * 501])
def test_reject_tax_data_requires_a_reason_without_writing_or_auditing(tax_admin, db, fleet, reason):
    client, _ = tax_admin
    profile = db.get(Perfil, fleet.service_a.profile_id)
    _tax_submission(profile)
    db.commit()

    response = client.post(f"{ADMIN_PROVIDER_PATH}/{profile.id}/reject_tax_data", json={"reason": reason})
    assert response.status_code == 422
    if reason is None or not reason.strip():
        assert response.json()["detail"] == "Ingresa un motivo de 1 a 500 caracteres."
    else:
        assert response.json()["detail"][0]["loc"] == ["body", "reason"]
    db.refresh(profile)
    assert (profile.tax_status, profile.tax_rejection_reason, profile.tax_reviewed_at) == ("pending", None, None)
    assert db.scalars(select(AdminAuditLog)).first() is None


def test_only_admin_detail_contains_signed_tax_evidence(tax_admin, db, fleet, monkeypatch):
    from amira_api import evidence_storage
    from amira_api.clock import utc_now
    from pydantic import SecretStr
    from test_provider_contract_insurance import FakePolicyStorage, SIGNED_BASE

    client, settings = tax_admin
    profile = db.get(Perfil, fleet.service_a.profile_id)
    _tax_submission(profile)
    db.commit()
    target = f"{ADMIN_PROVIDER_PATH}/{profile.id}"
    absent = client.get(target).json()["tax_data"]
    assert absent["has_evidence"] is False and absent["evidence_url"] is None

    key = f"tax-evidence/{profile.id}/evidence.pdf"
    profile.tax_evidence_key = key
    profile.tax_evidence_uploaded_at = utc_now()
    db.commit()
    storage = FakePolicyStorage()
    monkeypatch.setattr(evidence_storage, "_supabase_storage", lambda *_: storage)
    settings.supabase_url = "https://fake.example.test"
    settings.supabase_service_role_key = SecretStr("fake")
    settings.tax_evidence_bucket = "tax-evidence-test"
    detail = client.get(target)
    assert detail.status_code == 200
    assert detail.headers["cache-control"] == "no-store"
    tax_data = detail.json()["tax_data"]
    assert tax_data["has_evidence"] is True
    assert tax_data["evidence_url"] == f"{SIGNED_BASE}/{key}?token=signed"
    assert list(tax_data).count("evidence_url") == 1 and "tax_evidence_key" not in tax_data
    assert storage.signed == [(key, 300)]
    rows = client.get(ADMIN_PROVIDER_PATH).json()["items"]
    assert all("has_evidence" not in row and "evidence_url" not in row for row in rows)

    settings.tax_evidence_bucket = None
    unavailable = client.get(target).json()["tax_data"]
    assert unavailable["has_evidence"] is True and unavailable["evidence_url"] is None
    settings.admin_user_ids = set()
    assert client.get(target).status_code == 403
    assert storage.signed == [(key, 300)]


def test_admin_cannot_approve_legacy_tax_data_without_boleta_declaration(tax_admin, db, fleet):
    client, _ = tax_admin
    profile = db.get(Perfil, fleet.service_a.profile_id)
    _tax_submission(profile)
    profile.boleta_enabled_declared = False
    profile.boleta_enabled_declared_at = None
    db.commit()

    response = client.post(f"{ADMIN_PROVIDER_PATH}/{profile.id}/approve_tax_data", json={})
    assert response.status_code == 409
    assert response.json()["detail"] == "El transportista debe declarar su habilitación para emitir boleta electrónica."
    db.refresh(profile)
    assert (profile.tax_status, profile.tax_reviewed_at) == ("pending", None)
    assert db.scalars(select(AdminAuditLog)).first() is None


def test_admin_cannot_approve_unsent_tax_data_and_non_admin_cannot_access_it(tax_admin, db, fleet):
    client, settings = tax_admin
    profile = db.get(Perfil, fleet.service_a.profile_id)
    target = f"{ADMIN_PROVIDER_PATH}/{profile.id}"
    assert client.post(f"{target}/approve_tax_data", json={}).status_code == 409
    assert db.scalars(select(AdminAuditLog)).first() is None

    settings.admin_user_ids = set()
    assert client.get(ADMIN_PROVIDER_PATH, params={"tax_status": "pending"}).status_code == 403
    assert client.get(target).status_code == 403
    assert client.post(f"{target}/approve_tax_data", json={}).status_code == 403


def test_provider_list_and_detail_expose_nullable_location_names(db, fleet):
    from amira_api.admin.listing import ListFilters
    from amira_api.admin.people import detail
    from amira_api.admin.people_routes import download_people, list_people
    from amira_api.models import Commune, Region, ServicioDisponible

    ServicioDisponible.__table__.create(db.get_bind())
    profile = db.get(Perfil, fleet.service_a.profile_id)
    profile.commune_code = None
    db.flush()
    keys = ("commune_code", "commune_name", "region_name")

    def location(row):
        return tuple(row[key] for key in keys)

    page = list_people("providers", db, ListFilters())
    assert location(next(row for row in page["items"] if row["id"] == profile.id)) == (None, None, None)
    assert location(detail(db, "providers", profile.id)) == (None, None, None)

    db.add(Region(code="13", name="Región Metropolitana", order=13))
    db.flush()
    db.add(Commune(code="13123", region_code="13", name="Providencia"))
    db.flush()
    profile.commune_code = "13123"
    db.flush()
    page = list_people("providers", db, ListFilters(region="13"))
    assert [row["id"] for row in page["items"]] == [profile.id]
    assert location(page["items"][0]) == ("13123", "Providencia", "Región Metropolitana")
    assert location(detail(db, "providers", profile.id)) == location(page["items"][0])
    header = download_people("providers", db, ListFilters(region="13")).body.decode("utf-8-sig").splitlines()[0]
    assert header.endswith(",commune_code,tax_status")
    assert "commune_name" not in header and "region_name" not in header


ADMIN_TAX_PATH = "/api/admin/review/tax-data"


def test_tax_review_lists_submitted_providers_pending_first_and_signs_files_only_for_admin(
    tax_admin, db, fleet, monkeypatch,
):
    from datetime import datetime, timezone

    from pydantic import SecretStr
    from amira_api import evidence_storage
    from test_provider_contract_insurance import FakePolicyStorage, SIGNED_BASE

    client, settings = tax_admin
    company = db.get(Perfil, fleet.service_a.profile_id)
    solo = db.scalar(select(Perfil).where(Perfil.kind == "independent_driver"))
    draft = db.scalar(select(Perfil).where(Perfil.kind == "company", Perfil.id != company.id))
    for profile in (company, solo):
        _tax_submission(profile)
    company.company_tax_id = "76111222-3"
    solo.legal_name = None
    solo.owner.national_id = "11111111-1"
    solo.tax_status = "verified"
    solo.activity_certificate_key = None
    # The approved row is newer: pending must win over the default date sort.
    company.registered_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    solo.registered_at = datetime(2026, 11, 2, tzinfo=timezone.utc)
    certificate = company.activity_certificate_key = f"activity-certificates/{company.id}/test.pdf"
    boleta = company.tax_evidence_key = f"tax-evidence/{company.id}/test.webp"
    draft.activity_certificate_key = f"activity-certificates/{draft.id}/draft.pdf"
    draft.tax_status = "pending"
    db.commit()

    storage = FakePolicyStorage()
    monkeypatch.setattr(evidence_storage, "_supabase_storage", lambda *_: storage)
    settings.supabase_url = "https://fake.example.test"
    settings.supabase_service_role_key = SecretStr("fake")
    settings.tax_evidence_bucket = "tax-evidence-test"
    settings.tax_evidence_url_ttl_seconds = 45

    rows = client.get(ADMIN_TAX_PATH)
    assert rows.status_code == 200, rows.text
    assert rows.headers["cache-control"] == "no-store"
    assert [row["id"] for row in rows.json()["items"]] == [str(company.id), str(solo.id)]
    assert [row["id"] for row in client.get(ADMIN_TAX_PATH, params={"status": "verified"}).json()["items"]] == [str(solo.id)]
    assert client.get(ADMIN_TAX_PATH, params={"status": "rejected"}).json()["items"] == []
    assert client.get(f"{ADMIN_TAX_PATH}/{draft.id}").status_code == 404
    assert not storage.signed

    detail = client.get(f"{ADMIN_TAX_PATH}/{company.id}")
    assert detail.status_code == 200
    assert detail.headers["cache-control"] == "no-store"
    body = detail.json()
    assert {key: body[key] for key in (
        "name", "kind", "tax_id", "legal_name", "activity_code", "activity_description",
        "tax_address", "activity_start_date", "boleta_enabled_declared", "boleta_enabled_declared_at",
    )} == {
        "name": company.name, "kind": "company", "tax_id": "76111222-3",
        "legal_name": "Razón social de prueba", "activity_code": "492300", "activity_description": "Carga terrestre",
        "tax_address": "Calle Privada 10", "activity_start_date": "2020-01-02",
        "boleta_enabled_declared": True, "boleta_enabled_declared_at": "2026-11-30T12:00:00Z",
    }
    assert body["activity_certificate"] == {
        "url": f"{SIGNED_BASE}/{certificate}?token=signed", "kind": "pdf", "expires_in": 45,
    }
    assert body["boleta_evidence"] == {
        "url": f"{SIGNED_BASE}/{boleta}?token=signed", "kind": "image", "expires_in": 45,
    }
    solo_body = client.get(f"{ADMIN_TAX_PATH}/{solo.id}").json()
    assert solo_body["tax_id"] == "11111111-1"
    assert solo_body["legal_name"] == f"{solo.owner.first_name} {solo.owner.last_name}"
    assert solo_body["boleta_evidence"] is None
    settings.admin_user_ids = set()
    assert client.get(ADMIN_TAX_PATH).status_code == 403
    assert client.get(f"{ADMIN_TAX_PATH}/{company.id}").status_code == 403
    assert client.post(f"{ADMIN_TAX_PATH}/{company.id}/approve", json={}).status_code == 403
    assert storage.signed == [(certificate, 45), (boleta, 45)]


def test_tax_review_reuses_audit_and_both_routes_refuse_approval_without_certificate(tax_admin, db, fleet):
    client, _ = tax_admin
    profile = db.get(Perfil, fleet.service_a.profile_id)
    _tax_submission(profile)
    profile.activity_certificate_key = None
    db.commit()
    target = f"{ADMIN_TAX_PATH}/{profile.id}"
    assert client.post(f"{target}/approve", json={}).status_code == 409
    assert client.post(f"{ADMIN_PROVIDER_PATH}/{profile.id}/approve_tax_data", json={}).status_code == 409
    assert client.post(f"{target}/reject", json={"reason": " "}).status_code == 422
    assert profile.tax_status == "pending" and not db.scalars(select(AdminAuditLog)).all()

    assert client.post(f"{target}/reject", json={"reason": " Falta el PDF. "}).status_code == 200
    assert profile.tax_status == "rejected" and profile.tax_rejection_reason == "Falta el PDF."
    profile.tax_status = "pending"
    profile.activity_certificate_key = f"activity-certificates/{profile.id}/test.pdf"
    db.commit()
    assert client.post(f"{target}/approve", json={}).status_code == 200
    assert profile.tax_status == "verified" and profile.tax_rejection_reason is None
    assert {row.action: row.reason for row in db.scalars(select(AdminAuditLog))} == {
        "provider.approve_tax_data": None, "provider.reject_tax_data": "Falta el PDF.",
    }
