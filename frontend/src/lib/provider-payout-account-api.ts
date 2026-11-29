import { authenticatedApiFetch } from "@/lib/auth/account-api";
import { accountAccessMessage, ProviderRequestAccessError } from "@/lib/provider-request-access";
import type { ProviderPayoutAccount, ProviderPayoutAccountInput } from "@/lib/provider-payout-account";

const PAYOUT_ACCOUNT_PATH = "/api/provider/profile/payout-account";
class PayoutAccountRequestError extends Error {}

async function payoutAccountRequest(token: string, init: RequestInit): Promise<ProviderPayoutAccount> {
  const response = await authenticatedApiFetch(PAYOUT_ACCOUNT_PATH, token, process.env.NEXT_PUBLIC_API_URL, init);
  if (response.ok) return response.json() as Promise<ProviderPayoutAccount>;
  if (response.status === 401) throw new ProviderRequestAccessError("session");
  if (response.status === 403) throw new PayoutAccountRequestError("No tienes permiso para acceder a los datos de pago.");
  if (response.status === 422) {
    const body = await response.json().catch(() => null);
    if (Array.isArray(body?.detail)) {
      const messages = body.detail.flatMap((item: { msg?: unknown } | null) => typeof item?.msg === "string" ? [item.msg] : []);
      if (messages.length) throw new PayoutAccountRequestError(messages.join(" "));
    }
  }
  throw new PayoutAccountRequestError("No pudimos procesar tus datos de pago. Inténtalo nuevamente.");
}

export function requestPayoutAccount(token: string, signal: AbortSignal) {
  return payoutAccountRequest(token, { signal, headers: { Accept: "application/json" } });
}

export function savePayoutAccount(token: string, input: ProviderPayoutAccountInput) {
  return payoutAccountRequest(token, {
    method: "PUT",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function payoutAccountErrorMessage(error: unknown) {
  if (error instanceof ProviderRequestAccessError) return accountAccessMessage(error.reason, "profile");
  if (error instanceof PayoutAccountRequestError) return error.message;
  return "No pudimos conectar con el servidor. Inténtalo nuevamente.";
}
