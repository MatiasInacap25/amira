"use client";

import { useState } from "react";
import { ReceiptDialog } from "@/components/marketplace/service-documents";
import { formatClp } from "@/lib/chat-quotations";
import type { PayoutSettlement as PayoutSettlementData } from "@/lib/marketplace-api";
import { SETTLEMENT_NOTE, settlementAccountLabel } from "@/lib/payout-settlement";
import { payoutAccountTypeLabel } from "@/lib/provider-payout-account";
import { formatServiceDateTime } from "@/lib/service-status";

function statementRows(data: PayoutSettlementData): Array<[string, string]> {
  const { collected, commission, transferred } = data;
  return [
    ["Total cobrado por tu cuenta", formatClp(collected.amount)],
    ["Comisión Amira", commission ? formatClp(commission.total) : "Sin factura de comisión"],
    ...(commission ? [["Factura de comisión", `Factura N° ${commission.folio} · neto ${formatClp(commission.net)} + IVA ${formatClp(commission.iva)}`] as [string, string]] : []),
    ["Transferido a tu cuenta", formatClp(transferred.amount)],
    ["Cuenta de destino", settlementAccountLabel({
      bank: transferred.bank,
      accountTypeLabel: payoutAccountTypeLabel(transferred.accountType),
      accountNumberMasked: transferred.accountNumberMasked,
    })],
    ["Referencia de transferencia", transferred.reference],
    ["Fecha", formatServiceDateTime(transferred.date)],
  ];
}

function StatementList({ data, className }: { data: PayoutSettlementData; className?: string }) {
  return (
    <dl className={className}>
      {statementRows(data).map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function PayoutSettlement({ data }: { data: PayoutSettlementData }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <StatementList className="account-service-detail-facts" data={data} />
      {!data.reconciled && <p className="account-service-empty" role="alert">Los montos registrados no cuadran. Contacta a soporte.</p>}
      <p className="account-service-empty">{SETTLEMENT_NOTE}</p>
      <button className="button button-secondary" onClick={() => setOpen(true)} type="button">Ver comprobante</button>
      {open && (
        <ReceiptDialog onClose={() => setOpen(false)} titleId="payout-settlement-title">
          <p className="document-receipt-banner">COMPROBANTE SIMULADO · SIN VALIDEZ TRIBUTARIA</p>
          <header className="document-receipt-header">
            <h2 id="payout-settlement-title">Rendición del pago</h2>
            <p>{data.carrierName}{data.carrierTaxId ? ` · ${data.carrierTaxId}` : ""}</p>
          </header>
          <StatementList data={data} />
          <p className="document-receipt-concept">{SETTLEMENT_NOTE}</p>
        </ReceiptDialog>
      )}
    </>
  );
}
