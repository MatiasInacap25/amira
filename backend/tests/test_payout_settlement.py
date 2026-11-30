"""Payout settlement statement: built from stored records only, shared by the provider endpoint and the admin receipt."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from amira_api.clock import utc_now
from amira_api.models import Desembolso, Pago, Servicio, TaxDocument, Usuario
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

USER_ID = "00000000-0000-0000-0000-000000000001"
SETTLEMENT_KEYS = {
    "serviceId", "currency", "simulated", "carrierName", "carrierTaxId", "collected", "commission", "transferred",
    "reconciled",
}


def _release(db, fleet, amount: Decimal = Decimal("80000"), percent: int = 10):
    """Approved payment with its boleta, then a released payout on an account with bank data."""
    service = fleet.service_a
    complete(db, service, deadline_in=timedelta(minutes=-1))
    payment = add_approved_payment(db, service, amount)
    issue_boleta(db, service=service, payment=payment, customer=db.get(Usuario, service.customer_id),
                 carrier=service.provider_profile, now=utc_now())
    account = add_payout_account(db, service.provider_profile)
    account.bank_name, account.account_type = "Banco de Chile", "cuenta_corriente"
    account.account_number, account.holder_rut = "00123456789", "76111222-3"
    db.commit()
    summary = release_due_payouts(db, utc_now(), SimulatedPayoutProvider(app_env="test"), commission_percent=percent)
    assert summary.released == 1
    return service, payment


def test_builder_reconciles_collected_commission_and_transfer_from_stored_rows(db, fleet):
    from amira_api.payout_settlement import settlement_for_service

    service, _ = _release(db, fleet)
    view = settlement_for_service(db, service.id)

    assert view is not None
    assert view.service_id == service.id and view.simulated is True and view.currency == "CLP"
    assert view.collected.amount == 80000 and view.collected.boleta_folio == 1
    assert (view.commission.folio, view.commission.total, view.commission.net, view.commission.iva) == (1, 8000, 6723, 1277)
    assert view.transferred.amount == 72000
    assert view.transferred.reference == db.scalar(select(Desembolso.provider_payout_id))
    assert view.transferred.status == "released"
    assert (view.transferred.bank, view.transferred.account_type) == ("Banco de Chile", "cuenta_corriente")
    assert view.transferred.account_number_masked == "****6789"
    assert "00123456789" not in view.model_dump_json()
    assert view.transferred.holder_rut == "76111222-3"
    assert view.reconciled is True


def test_builder_flags_data_that_does_not_reconcile(db, fleet):
    from amira_api.payout_settlement import settlement_for_service

    service, _ = _release(db, fleet)
    payout = db.scalar(select(Desembolso))
    payout.net_amount = Decimal("70000")
    db.commit()

    view = settlement_for_service(db, service.id)

    assert view.transferred.amount == 70000
    assert view.reconciled is False


def test_builder_is_none_without_a_released_payout(db, fleet):
    from amira_api.payout_settlement import settlement_for_service

    add_approved_payment(db, fleet.service_a)
    assert settlement_for_service(db, fleet.service_a.id) is None


def test_admin_receipt_uses_the_stored_commission_not_the_current_setting(db, fleet):
    from amira_api.admin.transactions import payout_receipt

    _release(db, fleet, percent=10)
    receipt = payout_receipt(db, db.scalar(select(Desembolso.id)), Settings(app_env="test", payout_commission_percent=50))

    assert "72000" in receipt and "1277" in receipt
    assert "40000" not in receipt
    assert "N° 1" in receipt  # commission invoice folio
    assert "****6789" in receipt and "00123456789" not in receipt
    assert db.scalar(select(Desembolso.provider_payout_id)) in receipt
    assert "Comprobante de desembolso" in receipt


def test_provider_owner_reads_the_settlement(call, db, fleet):
    service, _ = _release(db, fleet)

    response = call("GET", f"/api/provider/services/{service.id}/settlement", as_auth_id=OWNER_AUTH)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == SETTLEMENT_KEYS
    assert body["serviceId"] == str(service.id) and body["simulated"] is True and body["reconciled"] is True
    assert (body["collected"]["amount"], body["commission"]["total"], body["transferred"]["amount"]) == (80000, 8000, 72000)
    assert body["transferred"]["accountNumberMasked"] == "****6789"
    assert "00123456789" not in response.text


def test_employed_driver_gets_403_for_the_settlement(call, db, fleet):
    service, _ = _release(db, fleet)
    assert call("GET", f"/api/provider/services/{service.id}/settlement", as_auth_id=EMPLOYED_DRIVER_AUTH).status_code == 403


def test_foreign_provider_gets_404_for_the_settlement(call, db, fleet):
    service, _ = _release(db, fleet)
    assert call("GET", f"/api/provider/services/{service.id}/settlement", as_auth_id=OUTSIDER_AUTH).status_code == 404


def test_settlement_before_the_payout_is_released_is_404_with_a_spanish_message(call, db, fleet):
    add_approved_payment(db, fleet.service_a)
    response = call("GET", f"/api/provider/services/{fleet.service_a.id}/settlement", as_auth_id=OWNER_AUTH)
    assert response.status_code == 404
    assert response.json()["detail"] == "Aún no se libera el pago de este servicio."
