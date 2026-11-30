"""Provider account statement: states, amounts, totals, period filter, CSV and authorization."""

import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from uuid import uuid4

import pytest
from sqlalchemy import select

from amira_api.clock import utc_now
from amira_api.models import Desembolso, Pago, Reclamo, Reembolso, Usuario
from amira_api.payout_service import release_due_payouts
from amira_api.settings import Settings
from amira_api.simulated_payout_provider import SimulatedPayoutProvider
from amira_api.tax_document_service import issue_boleta
from claim_support import add_approved_payment, add_payout_account, complete, db  # noqa: F401
from test_provider_service_actions import (  # noqa: F401  (fixture re-export)
    CUSTOMER_AUTH,
    EMPLOYED_DRIVER_AUTH,
    OUTSIDER_AUTH,
    OWNER_AUTH,
    call,
    fleet,
)

URL = "/api/provider/statement"
ROW_KEYS = {
    "serviceId", "serviceAt", "serviceTypeName", "originCommune", "destinationCommune", "paidAt", "collected",
    "commission", "transferred", "refunded", "payoutDate", "state", "estimated",
}


@pytest.fixture(autouse=True)
def refunds_table(db):
    Reembolso.__table__.create(db.get_bind(), checkfirst=True)


def _pay(db, service, amount="100000", paid_at=None) -> Pago:
    payment = add_approved_payment(db, service, Decimal(amount))
    payment.confirmed_at = paid_at or utc_now()
    db.commit()
    return payment


def _release(db, service, payment, percent=10) -> None:
    complete(db, service, deadline_in=timedelta(minutes=-1))
    issue_boleta(db, service=service, payment=payment, customer=db.get(Usuario, service.customer_id),
                 carrier=service.provider_profile, now=utc_now())
    add_payout_account(db, service.provider_profile)
    summary = release_due_payouts(db, utc_now(), SimulatedPayoutProvider(app_env="test"), commission_percent=percent)
    assert summary.released == 1


def _refund(db, payment, amount) -> None:
    db.add(Reembolso(id=uuid4(), payment_id=payment.id, provider="simulated", provider_refund_id=f"re_{uuid4().hex}",
                     idempotency_key=f"refund:{uuid4().hex}", amount=Decimal(amount), currency="CLP",
                     status="approved", confirmed_at=utc_now()))
    db.commit()


def _get(call, query="", auth=OWNER_AUTH):
    return call("GET", f"{URL}{query}", as_auth_id=auth)


def _by_service(body) -> dict:
    return {row["serviceId"]: row for row in body["items"]}


def test_released_payout_uses_the_stored_commission_even_if_the_setting_changes(call, db, fleet, monkeypatch):
    payment = _pay(db, fleet.service_a, "80000")
    _release(db, fleet.service_a, payment, percent=10)
    monkeypatch.setattr("amira_api.provider_statement.get_settings", lambda: Settings(app_env="test", payout_commission_percent=50))

    response = _get(call)

    assert response.status_code == 200, response.text
    row = response.json()["items"][0]
    assert set(row) == ROW_KEYS
    assert (row["state"], row["collected"], row["commission"], row["transferred"]) == ("pagado", 80000, 8000, 72000)
    assert row["estimated"] is False and row["payoutDate"] is not None and row["refunded"] == 0
    assert row["originCommune"] == "Santiago" and row["destinationCommune"] == "Valparaíso"
    assert row["serviceTypeName"] == "Mudanzas"


def test_unreleased_payment_is_por_liberar_with_an_estimate_from_the_current_setting(call, db, fleet, monkeypatch):
    _pay(db, fleet.service_a, "12345")
    monkeypatch.setattr("amira_api.provider_statement.get_settings", lambda: Settings(app_env="test", payout_commission_percent=10))

    row = _get(call).json()["items"][0]

    assert (row["state"], row["collected"], row["commission"], row["transferred"]) == ("por_liberar", 12345, 1235, 11110)
    assert row["estimated"] is True and row["payoutDate"] is None


def test_open_claim_makes_the_row_retenido(call, db, fleet):
    service = fleet.service_a
    _pay(db, service, "100000")
    service.status = "disputed"
    db.add(Reclamo(id=uuid4(), service_id=service.id, user_id=service.customer_id, reason="Daño", status="open"))
    db.commit()

    row = _get(call).json()["items"][0]

    assert row["state"] == "retenido" and row["estimated"] is True and row["collected"] == 100000


def test_fully_refunded_payment_is_reembolsado_with_zero_amounts(call, db, fleet):
    payment = _pay(db, fleet.service_a, "100000")
    _refund(db, payment, "100000")

    row = _get(call).json()["items"][0]

    assert (row["state"], row["collected"], row["commission"], row["transferred"], row["refunded"]) == (
        "reembolsado", 0, 0, 0, 100000)


def test_partial_refund_reduces_the_estimate_and_shows_the_refunded_amount(call, db, fleet, monkeypatch):
    payment = _pay(db, fleet.service_a, "100000")
    _refund(db, payment, "40000")
    monkeypatch.setattr("amira_api.provider_statement.get_settings", lambda: Settings(app_env="test", payout_commission_percent=10))

    row = _get(call).json()["items"][0]

    assert row["state"] == "por_liberar" and row["refunded"] == 40000
    assert (row["collected"], row["commission"], row["transferred"]) == (100000, 6000, 54000)


def test_services_without_an_approved_payment_are_excluded(call, db, fleet):
    _pay(db, fleet.service_a)
    pending = add_approved_payment(db, fleet.service_same_day)
    pending.status = "pending"
    db.commit()

    body = _get(call).json()

    assert body["total"] == 1 and [row["serviceId"] for row in body["items"]] == [str(fleet.service_a.id)]


def test_totals_sum_the_whole_period_by_state(call, db, fleet):
    paid = _pay(db, fleet.service_a, "80000")
    _release(db, fleet.service_a, paid, percent=10)
    _pay(db, fleet.service_same_day, "50000")  # por_liberar: estimated transfer 45000
    held = fleet.service_next_day
    _pay(db, held, "20000")
    held.status = "disputed"
    db.commit()

    body = _get(call, "?limit=1").json()

    assert len(body["items"]) == 1 and body["total"] == 3
    assert body["totals"] == {
        "collected": 150000, "commission": 8000, "transferred": 72000, "pendingRelease": 45000, "withheld": 18000,
    }


def test_period_filter_uses_the_payment_approval_date_in_santiago_days(call, db, fleet):
    _pay(db, fleet.service_a, paid_at=datetime(2026, 10, 10, 12, tzinfo=timezone.utc))
    _pay(db, fleet.service_same_day, paid_at=datetime(2026, 11, 1, 2, 30, tzinfo=timezone.utc))  # Oct 31 in Santiago
    _pay(db, fleet.service_next_day, paid_at=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))

    october = _get(call, "?from=2026-10-01&to=2026-10-31").json()
    november = _get(call, "?from=2026-11-01&to=2026-11-30").json()
    everything = _get(call).json()

    assert {row["serviceId"] for row in october["items"]} == {str(fleet.service_a.id), str(fleet.service_same_day.id)}
    assert [row["serviceId"] for row in november["items"]] == [str(fleet.service_next_day.id)]
    assert everything["total"] == 3 and october["totals"]["collected"] == 200000


def test_inverted_period_is_a_422(call, db, fleet):
    assert _get(call, "?from=2026-11-30&to=2026-11-01").status_code == 422


def test_statement_never_exposes_another_profiles_payments(call, db, fleet):
    _pay(db, fleet.solo_service)
    assert _get(call).json()["total"] == 0


def test_employed_driver_and_customer_cannot_read_the_statement(call, db, fleet):
    _pay(db, fleet.service_a)
    assert _get(call, auth=EMPLOYED_DRIVER_AUTH).status_code == 403
    assert _get(call, auth=CUSTOMER_AUTH).status_code in (403, 404)
    assert call("GET", f"{URL}/export.csv", as_auth_id=EMPLOYED_DRIVER_AUTH).status_code == 403
    assert call("GET", f"{URL}/export.csv", as_auth_id=CUSTOMER_AUTH).status_code in (403, 404)


def test_csv_has_spanish_headers_integer_amounts_and_no_account_numbers(call, db, fleet):
    payment = _pay(db, fleet.service_a, "80000", paid_at=datetime(2026, 10, 10, 12, tzinfo=timezone.utc))
    _release(db, fleet.service_a, payment)
    db.scalar(select(Desembolso)).payout_account.account_number = "00123456789"
    db.commit()
    _pay(db, fleet.service_same_day, "50000", paid_at=datetime(2026, 11, 20, 12, tzinfo=timezone.utc))

    response = call("GET", f"{URL}/export.csv?from=2026-10-01&to=2026-10-31", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="estado-de-cuenta.csv"' in response.headers["content-disposition"]
    rows = list(csv.reader(StringIO(response.text)))
    assert rows[0][:2] == ["Fecha de pago", "Servicio"] and "Cobrado (CLP)" in rows[0] and "Estado" in rows[0]
    assert len(rows) == 2
    record = dict(zip(rows[0], rows[1]))
    assert (record["Cobrado (CLP)"], record["Comisión (CLP)"], record["Transferido (CLP)"]) == ("80000", "8000", "72000")
    assert record["Estado"] == "Pagado" and record["Valores estimados"] == "no"
    assert "00123456789" not in response.text and "6789" not in response.text


def test_csv_dates_are_printed_in_chile_time_at_the_day_boundary(call, db, fleet):
    _pay(db, fleet.service_a, paid_at=datetime(2026, 11, 1, 2, 30, tzinfo=timezone.utc))  # Oct 31 in Santiago

    response = call("GET", f"{URL}/export.csv?from=2026-10-01&to=2026-10-31", as_auth_id=OWNER_AUTH)

    rows = list(csv.reader(StringIO(response.text)))
    assert len(rows) == 2 and dict(zip(rows[0], rows[1]))["Fecha de pago"] == "2026-10-31"
