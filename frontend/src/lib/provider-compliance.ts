export type CoverageType = "responsabilidad_civil" | "carga";
export type PolicyStatus = "pending" | "approved" | "rejected";

export type ProviderContract = {
  version: string;
  title: string;
  body: string;
  notice: string;
  accepted: boolean;
  accepted_at: string | null;
};

export type InsurancePolicy = {
  id: string;
  insurer: string;
  policy_number: string;
  coverage_type: CoverageType;
  insured_amount: number;
  valid_from: string;
  valid_to: string;
  status: PolicyStatus;
  rejection_reason: string | null;
  expired: boolean;
  counts: boolean;
  created_at: string;
};

export type InsurancePolicyList = { policies: InsurancePolicy[]; expires_in_days: number | null };

export const COVERAGE_TYPES = [
  { value: "responsabilidad_civil", label: "Responsabilidad civil" },
  { value: "carga", label: "Carga" },
] as const;

export function coverageTypeLabel(value: string) {
  return COVERAGE_TYPES.find((type) => type.value === value)?.label ?? value;
}

type PolicyDraft = {
  insurer: string;
  policyNumber: string;
  coverageType: string;
  insuredAmount: string;
  validFrom: string;
  validTo: string;
  pdfName: string;
};

// Mirrors the backend rules; the server stays the authority and answers the same Spanish messages.
export function policyFormErrors(draft: PolicyDraft) {
  const errors: Partial<Record<"insurer" | "policyNumber" | "coverageType" | "insuredAmount" | "validFrom" | "validTo" | "pdf", string>> = {};
  if (!draft.insurer.trim()) errors.insurer = "Ingresa la aseguradora.";
  if (!draft.policyNumber.trim()) errors.policyNumber = "Ingresa el número de póliza.";
  if (!COVERAGE_TYPES.some((type) => type.value === draft.coverageType)) errors.coverageType = "Selecciona un tipo de cobertura.";
  if (!/^[0-9]+$/.test(draft.insuredAmount) || Number(draft.insuredAmount) <= 0) {
    errors.insuredAmount = "Ingresa un monto asegurado mayor que cero.";
  }
  if (!draft.validFrom) errors.validFrom = "Ingresa la vigencia desde.";
  if (!draft.validTo) errors.validTo = "Ingresa la vigencia hasta.";
  else if (draft.validFrom && draft.validTo <= draft.validFrom) {
    errors.validTo = "La vigencia hasta debe ser posterior a la vigencia desde.";
  }
  if (!draft.pdfName) errors.pdf = "Adjunta el PDF de la póliza.";
  return errors;
}

type ChipPolicy = Pick<InsurancePolicy, "status" | "rejection_reason" | "expired">;
type Chip = { label: string; tone: "pending" | "verified" | "rejected" };

export function policyChip(policy: ChipPolicy): Chip {
  if (policy.status === "pending") return { label: "Pendiente de revisión", tone: "pending" };
  if (policy.status === "rejected") {
    return { label: policy.rejection_reason ? `Rechazada: ${policy.rejection_reason}` : "Rechazada", tone: "rejected" };
  }
  if (policy.expired) return { label: "Vencida", tone: "rejected" };
  return { label: "Aprobada", tone: "verified" };
}

export function expiryWarning(days: number | null): string | null {
  if (days === null) return null;
  if (days <= 0) return "Tu póliza vence hoy.";
  return `Tu póliza vence en ${days} ${days === 1 ? "día" : "días"}.`;
}

const CHILE_DATE = new Intl.DateTimeFormat("es-CL", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "America/Santiago" });

export function chileDate(value: string): string {
  return CHILE_DATE.format(new Date(value)).replaceAll("/", "-");
}

// Date-only values (YYYY-MM-DD) are calendar days: parsing them as instants would shift them in Chile time.
export function dateOnly(value: string): string {
  const [year, month, day] = value.split("-");
  return `${day}-${month}-${year}`;
}

export function contractAcceptedLabel(acceptedAt: string): string {
  return `Aceptado el ${chileDate(acceptedAt)}`;
}

// The declared content type is never trusted: a PDF starts with its signature.
export function hasPdfHeader(bytes: Uint8Array): boolean {
  const signature = [0x25, 0x50, 0x44, 0x46, 0x2d];
  return bytes.length >= signature.length && signature.every((byte, index) => bytes[index] === byte);
}
