export type PayoutAccountStatus = "pending" | "active" | "rejected" | "disabled";

export type PayoutAccount = {
  bank: string | null;
  account_type: string | null;
  account_number_masked: string;
  holder_rut: string | null;
  status: PayoutAccountStatus;
  payouts_enabled: boolean;
  created_at: string;
  updated_at: string;
};

export type ProviderPayoutAccount = {
  profile_rut: string | null;
  banks: string[];
  account: PayoutAccount | null;
  active_account: PayoutAccount | null;
};

export type ProviderPayoutAccountInput = {
  bank: string;
  account_type: string;
  account_number: string;
  holder_rut: string;
};

export const PAYOUT_ACCOUNT_TYPES = [
  { value: "corriente", label: "Cuenta corriente" },
  { value: "vista", label: "Cuenta vista / RUT" },
  { value: "ahorro", label: "Cuenta de ahorro" },
] as const;

const STATUS_CHIPS: Record<PayoutAccountStatus, { label: string; tone: "pending" | "verified" | "rejected" }> = {
  pending: { label: "Pendiente de revisión", tone: "pending" },
  active: { label: "Activa", tone: "verified" },
  rejected: { label: "Rechazada", tone: "rejected" },
  disabled: { label: "Deshabilitada", tone: "rejected" },
};

export function payoutStatusChip(status: PayoutAccountStatus) {
  return STATUS_CHIPS[status];
}

export function payoutAccountTypeLabel(value: string | null) {
  return PAYOUT_ACCOUNT_TYPES.find((type) => type.value === value)?.label ?? "";
}

type DraftCheck = { bank: string; banks: string[]; accountType: string; accountNumber: string; holderRutValid: boolean };

// Mirrors the backend rules; the server stays the authority and answers the same Spanish messages.
export function payoutAccountErrors(draft: DraftCheck) {
  const errors: Partial<Record<"bank" | "accountType" | "accountNumber" | "holderRut", string>> = {};
  if (!draft.banks.includes(draft.bank)) errors.bank = "Selecciona un banco de la lista.";
  if (!PAYOUT_ACCOUNT_TYPES.some((type) => type.value === draft.accountType)) errors.accountType = "Selecciona un tipo de cuenta válido.";
  if (!/^[0-9]{4,20}$/.test(draft.accountNumber)) errors.accountNumber = "Ingresa un número de cuenta de 4 a 20 dígitos.";
  if (!draft.holderRutValid) errors.holderRut = "Ingresa un RUT chileno válido.";
  return errors;
}
