export const SETTLEMENT_NOTE = "Comprobante informativo, no es un documento tributario. Pagos simulados.";

type AccountLabelInput = { bank: string | null; accountTypeLabel: string; accountNumberMasked: string };

// The API only ever sends the masked number (****1234); this label never carries more.
export function settlementAccountLabel({ bank, accountTypeLabel, accountNumberMasked }: AccountLabelInput): string {
  return [bank, accountTypeLabel, accountNumberMasked].filter(Boolean).join(" · ");
}
