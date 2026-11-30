"""Durable refund execution against fake transport and offline SQLite."""

import json
from decimal import Decimal

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.clock import utc_now
from amira_api.mercado_pago_provider import MercadoPagoProvider
from amira_api.models import Reembolso
from claim_support import add_approved_payment, db  # noqa: F401
from test_provider_service_actions import fleet  # noqa: F401


@pytest.mark.parametrize("fails", [False, True])
def test_refund_commits_intent_before_transport_and_preserves_the_key(db, fleet, fails):
    from amira_api.refund_service import execute_refund

    Reembolso.__table__.create(db.get_bind(), checkfirst=True)
    payment = add_approved_payment(db, fleet.service_a, Decimal("10001"))
    payment.provider = "mercado_pago"
    db.commit()
    payment_id = payment.id
    calls = []

    def handle(request):
        # The durable intent must be visible even if the caller's final transaction rolls back.
        with Session(db.get_bind()) as observer:
            intent = observer.scalar(select(Reembolso).where(Reembolso.payment_id == payment_id))
            assert intent.status in {"pending", "failed"}
            assert intent.amount == 9001
        calls.append(request.headers["X-Idempotency-Key"])
        assert request.url.path == "/v1/payments/123/refunds"
        assert json.loads(request.content) == {"amount": 9001}
        if fails and len(calls) == 1:
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(201, json={"id": 456, "payment_id": 123, "amount": 9001, "status": "approved"})

    provider = MercadoPagoProvider(access_token="fake", frontend_base_url="https://example.test",
                                    test_seller_id="test", transport=httpx.MockTransport(handle))

    def refund():
        result = execute_refund(db, provider, payment, Decimal("9001"), key="cancellation:test",
                                captured_payment_id="123", now=utc_now())
        db.commit()
        return result

    if fails:
        with pytest.raises(HTTPException, match="No pudimos confirmar el reembolso"):
            refund()
        assert db.query(Reembolso).one().failure_reason == "unavailable"
        assert fleet.service_a.status == "confirmed"

    assert refund().provider_refund_id == "456"
    assert refund().status == "approved"
    assert len(calls) == (2 if fails else 1) and len(set(calls)) == 1
    assert db.query(Reembolso).count() == 1


def test_mercado_pago_customer_cancellation_rounds_the_retention():
    from amira_api.service_cancellation import cancellation_amounts

    assert cancellation_amounts(Decimal("10001"), "customer", "mercado_pago") == (Decimal("9001"), Decimal("1000"))
    assert cancellation_amounts(Decimal("10001"), "customer", "simulated") == (Decimal("9000.9000"), Decimal("1000.1000"))


@pytest.mark.parametrize(("site", "amount"), [
    ("customer", 9001), ("provider", 10001), ("admin_cancel", 10001),
    ("admin_refund", 10001), ("claim", 10001), ("admin_retry_customer", 9001),
    ("admin_retry_rejected_customer", 9001),
])
def test_mercado_pago_refund_sites(db, fleet, monkeypatch, site, amount):
    from uuid import uuid4
    from amira_api import payment_routes
    from amira_api.admin.claim_service import resolve_claim
    from amira_api.admin.operations import cancel_admin_service
    from amira_api.admin.transactions import refund_payment
    from amira_api.models import AdminAuditLog, PaymentProviderTransaction, Reclamo
    from amira_api.service_cancellation import cancel_service
    from amira_api.settings import Settings

    for model in (Reembolso, AdminAuditLog, PaymentProviderTransaction):
        model.__table__.create(db.get_bind(), checkfirst=True)
    service = fleet.service_a
    payment = add_approved_payment(db, service, Decimal("10001"))
    payment.provider = "mercado_pago"
    payment.provider_payment_id = "preference-not-a-capture"
    db.add(PaymentProviderTransaction(provider_transaction_id="123", payment_id=payment.id,
                                      created_at=utc_now(), status="approved", amount=payment.amount))
    db.commit()

    calls = []

    def handle(request):
        calls.append(request)
        assert request.url.path == "/v1/payments/123/refunds"
        assert json.loads(request.content) == {"amount": amount}
        if site == "admin_retry_rejected_customer" and len(calls) == 1:
            return httpx.Response(400, json={"cause": [{"code": 4040}]})
        if site == "admin_retry_customer" and len(calls) == 1:
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(201, json={"id": 456, "payment_id": 123, "amount": amount, "status": "approved"})

    adapter = MercadoPagoProvider(access_token="fake", frontend_base_url="https://example.test",
                                   test_seller_id="test", transport=httpx.MockTransport(handle))
    monkeypatch.setattr(payment_routes, "get_payment_provider", lambda _: adapter)
    settings = Settings(payment_provider="mercado_pago")
    admin = uuid4()
    reason = "Requested by the customer."
    if site == "admin_cancel":
        cancel_admin_service(db, service.id, admin, reason, settings)
    elif site == "admin_refund":
        refund_payment(db, payment.id, admin, reason, settings)
    elif site == "claim":
        service.status = "disputed"
        claim = Reclamo(id=uuid4(), service_id=service.id, user_id=service.customer_id, reason=reason, status="open")
        db.add(claim)
        db.commit()
        resolve_claim(db, claim.id, admin, "customer", reason, settings)
        assert claim.status == "resolved"
    elif site.startswith("admin_retry_"):
        with pytest.raises(HTTPException, match="No pudimos confirmar el reembolso"):
            cancel_service(db, service.id, "customer", resolve_provider=lambda _: adapter)
        assert service.status == "confirmed"
        refund_payment(db, payment.id, admin, reason, settings)
        assert service.cancelled_by == "customer"
        same_key = calls[0].headers["X-Idempotency-Key"] == calls[1].headers["X-Idempotency-Key"]
        assert same_key == (site == "admin_retry_customer")
        if site == "admin_retry_rejected_customer":
            assert db.scalar(select(Reembolso.amount).where(Reembolso.status == "rejected")) == 9001
    else:
        cancel_service(db, service.id, site, resolve_provider=lambda _: adapter)
        db.commit()
    refund = db.query(Reembolso).filter_by(status="approved").one()
    assert (refund.amount, refund.provider_refund_id, refund.status) == (amount, "456", "approved")
    assert service.status == "cancelled"
    assert service.cancellation_retained_amount == 10001 - amount
    assert len(calls) == (2 if site.startswith("admin_retry_") else 1)


@pytest.mark.parametrize(("case", "statuses"), [
    ("already", ["approved"]), ("rejected", ["rejected", "approved"]),
    ("transient", ["failed", "approved"]), ("pending", ["pending", "approved"]),
    ("lookup_refused", ["pending", "pending", "approved"]),
])
def test_cancellation_reconciles_refund_intent(db, fleet, case, statuses):
    from uuid import uuid4
    from amira_api.models import PaymentProviderTransaction
    from amira_api.refund_service import ensure_no_unresolved_refund
    from amira_api.service_cancellation import cancel_service

    Reembolso.__table__.create(db.get_bind(), checkfirst=True)
    service = fleet.service_a
    payment = add_approved_payment(db, service, Decimal("10001"))
    payment.provider = "mercado_pago"
    PaymentProviderTransaction.__table__.create(db.get_bind(), checkfirst=True)
    db.add(PaymentProviderTransaction(provider_transaction_id="123", payment_id=payment.id,
                                      created_at=utc_now(), status="approved"))
    if case != "transient":  # Other cases also exercise backward compatibility with actor-suffixed keys.
        db.add(Reembolso(id=uuid4(), payment_id=payment.id, provider=payment.provider, provider_refund_id="pending:test",
                         idempotency_key=f"service:{service.id}:cancellation:customer", captured_payment_id="123",
                         amount=9001, currency="CLP", status="failed"))
    db.commit()
    calls = []

    def handle(request):
        calls.append((request.method, request.headers.get("X-Idempotency-Key")))
        n = len(calls)
        if n == 1 and case in {"already", "rejected"}:
            return httpx.Response(400, json={"cause": [{"code": 4296 if case == "already" else 4040}]})
        if n == 1 and case == "transient":
            raise httpx.ReadTimeout("timeout", request=request)
        if n == 2 and case == "lookup_refused":
            return httpx.Response(404, json={})
        if request.method == "GET":
            assert request.url.path == "/v1/payments/123/refunds/456"
        return httpx.Response(201, json={"id": 456, "payment_id": 123, "amount": 9001,
                                       "status": "pending" if n == 1 and case.startswith(("pending", "lookup")) else "approved"})

    adapter = MercadoPagoProvider(access_token="fake", frontend_base_url="https://example.test",
                                   test_seller_id="test", transport=httpx.MockTransport(handle))
    for i, status in enumerate(statuses):
        if status == "approved":
            assert cancel_service(db, service.id, "provider" if i and case != "rejected" else "customer",
                                  resolve_provider=lambda _: adapter)
            db.commit()
        else:
            with pytest.raises(HTTPException):
                cancel_service(db, service.id, "customer", resolve_provider=lambda _: adapter)
        assert db.scalars(select(Reembolso.status)).all().count(status) == 1
        assert service.status == ("cancelled" if status == "approved" else "confirmed")
        if status == "rejected":
            ensure_no_unresolved_refund(db, service.id)
    assert service.cancellation_retained_amount == 1000
    if case == "transient":
        assert db.query(Reembolso).one().idempotency_key.endswith(f":{payment.id}:9001")
    assert [method for method, _ in calls] == (["POST"] + ["GET"] * (len(statuses) - 1)
                                              if case in {"pending", "lookup_refused"} else ["POST"] * len(statuses))
    if case in {"transient", "rejected"}:
        assert (calls[0][1] == calls[1][1]) == (case == "transient")
