import { authenticatedApiFetch } from "@/lib/auth/account-api";
import type { InsurancePolicy, InsurancePolicyList, ProviderContract } from "@/lib/provider-compliance";
import { accountAccessMessage, ProviderRequestAccessError } from "@/lib/provider-request-access";

const BASE_PATH = "/api/provider/profile";
const GENERIC_MESSAGE = "No pudimos procesar la solicitud. Inténtalo nuevamente.";
class ComplianceRequestError extends Error {}

async function detailMessage(response: Response): Promise<string | null> {
  const body = await response.json().catch(() => null);
  if (typeof body?.detail === "string") return body.detail;
  if (Array.isArray(body?.detail)) {
    const messages = body.detail.flatMap((item: { msg?: unknown } | null) => typeof item?.msg === "string" ? [item.msg] : []);
    if (messages.length) return messages.join(" ");
  }
  return null;
}

async function complianceRequest<T>(path: string, token: string, init: RequestInit): Promise<T> {
  const response = await authenticatedApiFetch(`${BASE_PATH}${path}`, token, process.env.NEXT_PUBLIC_API_URL, init);
  if (response.ok) return response.json() as Promise<T>;
  if (response.status === 401) throw new ProviderRequestAccessError("session");
  if (response.status === 403) throw new ComplianceRequestError("No tienes permiso para acceder a esta sección.");
  // 409 (stale contract), 413, 415 and 422 carry a Spanish message written for the user.
  if ([409, 413, 415, 422, 502].includes(response.status)) {
    throw new ComplianceRequestError((await detailMessage(response)) ?? GENERIC_MESSAGE);
  }
  throw new ComplianceRequestError(GENERIC_MESSAGE);
}

// A response that is not the expected shape is an error, never a half-rendered section.
function expectShape<T>(value: T, valid: boolean): T {
  if (!valid) throw new ComplianceRequestError(GENERIC_MESSAGE);
  return value;
}

export async function requestContract(token: string, signal: AbortSignal) {
  const contract = await complianceRequest<ProviderContract>("/contract", token, { signal, headers: { Accept: "application/json" } });
  return expectShape(contract, typeof contract?.body === "string" && typeof contract.version === "string");
}

export function acceptContract(token: string, version: string) {
  return complianceRequest<ProviderContract>("/contract/accept", token, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ version }),
  });
}

export async function requestInsurancePolicies(token: string, signal: AbortSignal) {
  const list = await complianceRequest<InsurancePolicyList>("/insurance-policies", token, { signal, headers: { Accept: "application/json" } });
  return expectShape(list, Array.isArray(list?.policies));
}

export type InsurancePolicyInput = {
  insurer: string;
  policy_number: string;
  coverage_type: string;
  insured_amount: string;
  valid_from: string;
  valid_to: string;
  pdf: File;
};

export function createInsurancePolicy(token: string, input: InsurancePolicyInput) {
  const form = new FormData();
  for (const [key, value] of Object.entries(input)) form.append(key, value);
  // The browser sets the multipart boundary, so no Content-Type header here.
  return complianceRequest<InsurancePolicy>("/insurance-policies", token, { method: "POST", headers: { Accept: "application/json" }, body: form });
}

export function requestPolicyPdfUrl(token: string, policyId: string) {
  return complianceRequest<{ url: string; expires_in: number }>(
    `/insurance-policies/${encodeURIComponent(policyId)}/pdf-url`, token, { headers: { Accept: "application/json" } },
  );
}

export function complianceErrorMessage(error: unknown) {
  if (error instanceof ProviderRequestAccessError) return accountAccessMessage(error.reason, "profile");
  if (error instanceof ComplianceRequestError) return error.message;
  return "No pudimos conectar con el servidor. Inténtalo nuevamente.";
}
