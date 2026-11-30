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
class TaxDataRequestError extends Error {}

async function taxDataRequest(token: string, init: RequestInit): Promise<ProviderTaxData> {
  const response = await authenticatedApiFetch(TAX_DATA_PATH, token, process.env.NEXT_PUBLIC_API_URL, init);
  if (response.ok) return response.json() as Promise<ProviderTaxData>;
  if (response.status === 401) throw new ProviderRequestAccessError("session");
  if (response.status === 403) throw new TaxDataRequestError("No tienes permiso para acceder a estos datos tributarios.");
  if (response.status === 422) {
    const body = await response.json().catch(() => null);
    if (Array.isArray(body?.detail)) {
      const messages = body.detail.flatMap((item: { msg?: unknown } | null) => typeof item?.msg === "string" ? [item.msg] : []);
      if (messages.length) throw new TaxDataRequestError(messages.join(" "));
    }
  }
  throw new TaxDataRequestError("No pudimos procesar tus datos tributarios. Inténtalo nuevamente.");
}

export function requestTaxData(token: string, signal: AbortSignal) {
  return taxDataRequest(token, { signal, headers: { Accept: "application/json" } });
}

export function saveTaxData(token: string, input: ProviderTaxDataInput) {
  return taxDataRequest(token, {
    method: "PUT",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function taxDataErrorMessage(error: unknown) {
  if (error instanceof ProviderRequestAccessError) return accountAccessMessage(error.reason, "profile");
  if (error instanceof TaxDataRequestError) return error.message;
  return "No pudimos conectar con el servidor. Inténtalo nuevamente.";
}
