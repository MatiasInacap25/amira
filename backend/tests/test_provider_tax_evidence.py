"""Owner-only boleta evidence routes over in-memory SQLite and fake object storage."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from amira_api import evidence_storage
from amira_api.auth import get_current_user
from amira_api.clock import utc_now
from amira_api.db import get_db_session
from amira_api.main import app
from amira_api.settings import Settings, get_settings
from test_provider_contract_insurance import Api, FakePolicyStorage, PDF, SIGNED_BASE
from test_provider_profile_routes import (  # noqa: F401
    COMPANY_DRIVER_AUTH, INDEPENDENT_AUTH, OWNER_AUTH, TAX_PATH, db, scenario,
)

EVIDENCE = f"{TAX_PATH}/evidence"
LINK = f"{EVIDENCE}/url"


@pytest.fixture
def harness(db, scenario, monkeypatch):
    storage = FakePolicyStorage()

    def fake_adapter(_url, _key, bucket):
        assert bucket == "tax-evidence-test"
        return storage

    monkeypatch.setattr(evidence_storage, "_supabase_storage", fake_adapter)
    settings = dict(supabase_url="https://fake.example.test", supabase_service_role_key="fake", tax_evidence_bucket="tax-evidence-test")
    app.dependency_overrides.update({
        get_db_session: lambda: db,
        get_settings: lambda: Settings(_env_file=None, **settings),
    })
    company = scenario["company"]
    company.activity_certificate_key = None
    scenario["solo"].activity_certificate_key = None
    company.boleta_enabled_declared = True
    company.boleta_enabled_declared_at = utc_now()
    company.tax_status = "verified"
    company.tax_reviewed_at = utc_now()
    db.commit()
    try:
        with TestClient(app) as client:
            yield Api(client), storage, company, settings
    finally:
        for dependency in (get_db_session, get_settings, get_current_user):
            app.dependency_overrides.pop(dependency, None)


def upload(api, content=PDF, caller=OWNER_AUTH):
    return api.request("POST", EVIDENCE, as_auth_id=caller, files={
        "file": ("untrusted.html", content, "text/html"),
    })


@pytest.mark.parametrize(("content", "mime", "extension"), [
    (PDF, "application/pdf", "pdf"),
    (b"\xff\xd8\xfftest", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"RIFF\x10\x00\x00\x00WEBP", "image/webp", "webp"),
])
def test_upload_matches_magic_bytes_and_reopens_tax_review(harness, db, content, mime, extension):
    api, storage, profile, _ = harness
    approved_date = profile.boleta_enabled_declared_at
    response = upload(api, content)
    assert response.status_code == 201, response.text
    db.refresh(profile)
    key = profile.tax_evidence_key
    prefix, filename = key.rsplit("/", 1)
    assert prefix == f"tax-evidence/{profile.id}"
    stem, actual_extension = filename.split(".")
    assert UUID(stem).version == 4 and actual_extension == extension
    assert storage.uploads == {key: (content, mime)}
    body = response.json()
    assert body["status"] == "pending" and body["reviewed_at"] is None and body["rejection_reason"] is None
    assert body["has_evidence"] is True and body["evidence_uploaded_at"].endswith("Z")
    assert key not in response.text and "evidence_url" not in body
    assert profile.tax_evidence_uploaded_at is not None
    assert profile.boleta_enabled_declared_at == approved_date
    assert api.request("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json() == body


@pytest.mark.parametrize(("content", "bucket", "limit", "status"), [
    (b"<html>not evidence", "tax-evidence-test", 1024, 415),
    (PDF, "tax-evidence-test", 8, 413),
    (PDF, None, 1024, 503),
])
def test_invalid_or_unconfigured_upload_leaves_tax_data_unchanged(harness, content, bucket, limit, status):
    api, storage, _, settings = harness
    settings.update(tax_evidence_bucket=bucket, tax_evidence_max_bytes=limit)
    before = api.request("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json()
    assert upload(api, content).status_code == status
    assert storage.uploads == {} and storage.deleted == []
    assert api.request("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json() == before


def test_storage_failure_preserves_previous_attachment_and_review(harness, db):
    api, storage, profile, _ = harness
    assert upload(api).status_code == 201
    key = profile.tax_evidence_key
    profile.tax_status = "verified"
    db.commit()
    storage.fail_upload = True
    assert upload(api).status_code == 502
    db.refresh(profile)
    assert profile.tax_status == "verified" and profile.tax_evidence_key == key
    assert set(storage.uploads) == {key} and storage.deleted == []


def test_upload_requires_saved_declaration_instead_of_inventing_tax_submission(harness, db):
    api, storage, profile, _ = harness
    profile.boleta_enabled_declared = False
    profile.boleta_enabled_declared_at = profile.tax_reviewed_at = profile.tax_status = None
    db.commit()
    assert upload(api).status_code == 409
    db.refresh(profile)
    assert profile.tax_status is None and storage.uploads == {}


def test_owner_can_sign_replace_and_remove_but_other_users_cannot(harness, db):
    api, storage, profile, settings = harness
    for path, method in [(EVIDENCE, "DELETE"), (LINK, "GET")]:
        assert api.request(method, path, as_auth_id=COMPANY_DRIVER_AUTH).status_code == 403
    assert upload(api, caller=COMPANY_DRIVER_AUTH).status_code == 403
    assert api.request("GET", LINK, as_auth_id=OWNER_AUTH).status_code == 404
    assert storage.signed == []

    assert upload(api).status_code == 201
    first = profile.tax_evidence_key
    assert api.request("GET", LINK, as_auth_id=INDEPENDENT_AUTH).status_code == 404
    signed = api.request("GET", LINK, as_auth_id=OWNER_AUTH)
    assert signed.json() == {"url": f"{SIGNED_BASE}/{first}?token=signed", "expires_in": 300, "kind": "pdf"}
    assert signed.headers["cache-control"] == "no-store"
    assert storage.signed == [(first, 300)]

    settings["tax_evidence_url_ttl_seconds"] = 48
    replacement = upload(api, b"\x89PNG\r\n\x1a\n")
    assert replacement.status_code == 201
    second = profile.tax_evidence_key
    assert second != first and storage.deleted == [first]
    replacement_link = api.request("GET", LINK, as_auth_id=OWNER_AUTH).json()
    assert replacement_link["expires_in"] == 48
    assert replacement_link["kind"] == "image"
    assert storage.signed[-1] == (second, 48)

    profile.tax_status = "rejected"
    profile.tax_rejection_reason = "Revisa el comprobante."
    profile.tax_reviewed_at = utc_now()
    db.commit()
    removed = api.request("DELETE", EVIDENCE, as_auth_id=OWNER_AUTH)
    assert removed.status_code == 200
    assert removed.json() == {
        **replacement.json(), "status": "pending", "has_evidence": False, "evidence_uploaded_at": None,
    }
    db.refresh(profile)
    assert profile.tax_evidence_key is None and profile.tax_evidence_uploaded_at is None
    assert profile.tax_rejection_reason is None and profile.tax_reviewed_at is None
    assert storage.deleted == [first, second]
    assert api.request("GET", LINK, as_auth_id=OWNER_AUTH).status_code == 404


def test_replacement_does_not_delete_referenced_blob_when_commit_acknowledgement_is_lost(harness, db, monkeypatch):
    api, storage, profile, _ = harness
    assert upload(api).status_code == 201
    previous_key = profile.tax_evidence_key
    commit = db.commit

    def commit_then_lose_acknowledgement():
        commit()
        raise RuntimeError("Lost database commit acknowledgement")

    monkeypatch.setattr(db, "commit", commit_then_lose_acknowledgement)
    with pytest.raises(RuntimeError, match="Lost database commit acknowledgement"):
        upload(api, b"\x89PNG\r\n\x1a\n")
    db.refresh(profile)
    assert profile.tax_evidence_key != previous_key
    assert set(storage.uploads) == {previous_key, profile.tax_evidence_key}
    assert storage.deleted == []


CERTIFICATE = f"{TAX_PATH}/activity-certificate"


def upload_certificate(api, content=PDF, caller=OWNER_AUTH):
    return api.request("POST", CERTIFICATE, as_auth_id=caller, files={
        "file": ("untrusted.html", content, "text/html"),
    })


@pytest.mark.parametrize(("content", "mime", "extension"), [
    (PDF, "application/pdf", "pdf"),
    (b"\xff\xd8\xfftest", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"RIFF\x10\x00\x00\x00WEBP", "image/webp", "webp"),
])
def test_activity_certificate_upload_before_first_submission_keeps_tax_data_unsubmitted(harness, db, content, mime, extension):
    api, storage, profile, _ = harness
    profile.boleta_enabled_declared = False
    profile.boleta_enabled_declared_at = None
    profile.tax_status = profile.tax_reviewed_at = None
    assert profile.activity_start_date is None
    db.commit()
    response = upload_certificate(api, content)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] is None
    assert not body["declares_active_activities"] and not body["boleta_enabled_declared"]
    assert body["has_activity_certificate"] and body["activity_certificate_uploaded_at"].endswith("Z")
    assert api.request("GET", TAX_PATH, as_auth_id=OWNER_AUTH).json() == body
    db.refresh(profile)
    assert profile.tax_status is None and profile.activity_start_date is None
    key = profile.activity_certificate_key
    prefix, filename = key.rsplit("/", 1)
    assert prefix == f"activity-certificates/{profile.id}"
    stem, actual_extension = filename.split(".")
    assert UUID(stem).version == 4 and actual_extension == extension
    assert storage.uploads == {key: (content, mime)}
    assert key not in response.text


def test_activity_certificate_validation_ownership_and_replacement(harness, db):
    api, storage, profile, settings = harness
    assert upload_certificate(api, caller=COMPANY_DRIVER_AUTH).status_code == 403
    assert api.request("GET", f"{CERTIFICATE}/url", as_auth_id=COMPANY_DRIVER_AUTH).status_code == 403
    assert upload_certificate(api, b"<html>").status_code == 415
    settings["activity_certificate_max_bytes"] = 8
    assert upload_certificate(api).status_code == 413
    assert not storage.uploads and not storage.signed
    settings.pop("activity_certificate_max_bytes")
    assert upload_certificate(api).status_code == 201
    first = profile.activity_certificate_key
    profile.tax_status = "rejected"
    profile.tax_rejection_reason = "Revisa el archivo."
    profile.tax_reviewed_at = utc_now()
    profile.public_activated_at = utc_now()
    db.commit()
    result = upload_certificate(api, b"\x89PNG\r\n\x1a\n")
    assert result.status_code == 201
    assert (result.json()["status"], result.json()["reviewed_at"], result.json()["rejection_reason"]) == ("pending", None, None)
    second = profile.activity_certificate_key
    assert second != first and storage.deleted == [first]
    assert profile.public_activated_at is not None
    assert api.request("GET", f"{CERTIFICATE}/url", as_auth_id=INDEPENDENT_AUTH).status_code == 404
    signed = api.request("GET", f"{CERTIFICATE}/url", as_auth_id=OWNER_AUTH)
    assert signed.headers["cache-control"] == "no-store"
    assert signed.json() == {"url": f"{SIGNED_BASE}/{second}?token=signed", "expires_in": 300, "kind": "image"}
