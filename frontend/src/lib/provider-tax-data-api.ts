import { authenticatedApiFetch } from "@/lib/auth/account-api";
import { accountAccessMessage, ProviderRequestAccessError } from "@/lib/provider-request-access";

export type ProviderTaxData = {
  legal_name: string | null;
  tax_id: string | null;
  activity_code: string | null;
  activity_description: string | null;
  tax_address: string | null;
  tax_commune_code: string | null;
  activity_start_date: string | null;
  declares_active_activities: boolean;
  boleta_enabled_declared: boolean;
  boleta_enabled_declared_at: string | null;
  has_activity_certificate: boolean;
  activity_certificate_uploaded_at: string | null;
  has_evidence: boolean;
  evidence_uploaded_at: string | null;
  status: "pending" | "verified" | "rejected" | null;
  rejection_reason: string | null;
  reviewed_at: string | null;
};

export type ProviderTaxDataInput = {
  legal_name?: string;
  activity_code: string;
  activity_description: string;
  tax_address: string;
  tax_commune_code: string;
  activity_start_date: string;
  declares_active_activities: true;
  boleta_enabled_declared: true;
};

const TAX_DATA_PATH = "/api/provider/profile/tax-data";
const CERTIFICATE_PATH = `${TAX_DATA_PATH}/activity-certificate`;
const TAX_EVIDENCE_PATH = `${TAX_DATA_PATH}/evidence`;
type TaxEvidenceUrl = { url: string; expires_in: number; kind: "pdf" | "image" };
class TaxDataRequestError extends Error {}

async function taxDataRequest<T>(token: string, path: string, init: RequestInit): Promise<T> {
  const response = await authenticatedApiFetch(path, token, process.env.NEXT_PUBLIC_API_URL, init);
  if (response.ok) return response.json() as Promise<T>;
  if (response.status === 401) throw new ProviderRequestAccessError("session");
  if (response.status === 403) throw new TaxDataRequestError("No tienes permiso para acceder a estos datos tributarios.");
  if (response.status === 422) {
    const body = await response.json().catch(() => null);
    if (Array.isArray(body?.detail)) {
      const messages = body.detail.flatMap((item: { msg?: unknown } | null) => typeof item?.msg === "string" ? [item.msg] : []);
      if (messages.length) throw new TaxDataRequestError(messages.join(" "));
    }
  }
  if (path !== TAX_DATA_PATH && [404, 409, 413, 415, 502, 503].includes(response.status)) {
    const body = await response.json().catch(() => null);
    if (typeof body?.detail === "string") throw new TaxDataRequestError(body.detail);
  }
  throw new TaxDataRequestError("No pudimos procesar tus datos tributarios. Inténtalo nuevamente.");
}

export function requestTaxData(token: string, signal: AbortSignal) {
  return taxDataRequest<ProviderTaxData>(token, TAX_DATA_PATH, { signal, headers: { Accept: "application/json" } });
}

export function saveTaxData(token: string, input: ProviderTaxDataInput) {
  return taxDataRequest<ProviderTaxData>(token, TAX_DATA_PATH, {
    method: "PUT",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

function uploadTaxAttachment(token: string, path: string, file: File) {
  const body = new FormData();
  body.set("file", file);
  return taxDataRequest<ProviderTaxData>(token, path, { method: "POST", body });
}

export function uploadActivityCertificate(token: string, file: File) {
  return uploadTaxAttachment(token, CERTIFICATE_PATH, file);
}

export function requestActivityCertificateUrl(token: string) {
  return taxDataRequest<TaxEvidenceUrl>(token, `${CERTIFICATE_PATH}/url`, {});
}

export function uploadTaxEvidence(token: string, file: File) {
  return uploadTaxAttachment(token, TAX_EVIDENCE_PATH, file);
}

export function removeTaxEvidence(token: string) {
  return taxDataRequest<ProviderTaxData>(token, TAX_EVIDENCE_PATH, { method: "DELETE" });
}

export function requestTaxEvidenceUrl(token: string) {
  return taxDataRequest<TaxEvidenceUrl>(token, `${TAX_EVIDENCE_PATH}/url`, {});
}

export function taxDataErrorMessage(error: unknown) {
  if (error instanceof ProviderRequestAccessError) return accountAccessMessage(error.reason, "profile");
  if (error instanceof TaxDataRequestError) return error.message;
  return "No pudimos conectar con el servidor. Inténtalo nuevamente.";
}
