"""Payout settlement statement (rendición), read from stored records only.

It shows what was collected on the carrier's behalf (approved payment and its boleta), Amira's commission invoice, and
what was transferred (the payout and its account). The commission is never recomputed from the current setting: the
stored commission invoice is the source. When the stored rows do not add up, ``reconciled`` is false instead of hiding it.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.models import CuentaDesembolso, Desembolso, Pago, TaxDocument
from amira_api.payout_service import RELEASED
from amira_api.payout_settlement_schemas import (
    PayoutSettlementView,
    SettlementCollected,
    SettlementCommission,
    SettlementTransferred,
)
from amira_api.tax_document_service import BOLETA, COMMISSION_INVOICE, carrier_party


def _document(session: Session, service_id: UUID, tipo: str) -> TaxDocument | None:
    return session.scalar(select(TaxDocument).where(TaxDocument.service_id == service_id, TaxDocument.type == tipo))


def _masked(account: CuentaDesembolso | None) -> str:
    number = (account.account_number if account else None) or ""
    return f"****{number[-4:]}" if number else ""


def settlement_for_payout(session: Session, payout: Desembolso) -> PayoutSettlementView:
    payment = session.get(Pago, payout.payment_id)
    account = session.get(CuentaDesembolso, payout.payout_account_id)
    boleta = _document(session, payout.service_id, BOLETA)
    invoice = _document(session, payout.service_id, COMMISSION_INVOICE)
    carrier = carrier_party(payout.beneficiary_profile)
    collected = int(payment.amount)
    transferred = int(payout.net_amount)
    return PayoutSettlementView(
        service_id=payout.service_id,
        currency="CLP",
        simulated=True,
        carrier_name=carrier.name,
        carrier_tax_id=carrier.tax_id,
        collected=SettlementCollected(
            amount=collected,
            boleta_folio=boleta.folio if boleta else None,
            issuer_name=boleta.issuer_name if boleta else None,
            issuer_tax_id=boleta.issuer_tax_id if boleta else None,
        ),
        commission=SettlementCommission(
            folio=invoice.folio, net=int(invoice.net), iva=int(invoice.iva), total=int(invoice.total),
            issued_at=invoice.issued_at,
        ) if invoice else None,
        transferred=SettlementTransferred(
            amount=transferred,
            reference=payout.provider_payout_id,
            status=payout.status,
            date=payout.confirmed_at or payout.created_at,
            bank=account.bank_name if account else None,
            account_type=account.account_type if account else None,
            account_number_masked=_masked(account),
            holder_rut=account.holder_rut if account else None,
        ),
        reconciled=invoice is not None and collected - int(invoice.total) == transferred,
    )


def settlement_for_service(session: Session, service_id: UUID) -> PayoutSettlementView | None:
    """The statement of the service's released payout, or None while nothing was released."""
    payout = session.scalar(
        select(Desembolso).where(Desembolso.service_id == service_id, Desembolso.status == RELEASED)
        .order_by(Desembolso.created_at, Desembolso.id).limit(1)
    )
    return settlement_for_payout(session, payout) if payout is not None else None
