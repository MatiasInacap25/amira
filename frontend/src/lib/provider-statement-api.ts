import { authenticatedApiFetch } from "@/lib/auth/account-api";
import { accountAccessMessage, ProviderRequestAccessError } from "@/lib/provider-request-access";
import { statementQuery, type StatementPage } from "@/lib/provider-statement";

const STATEMENT_PATH = "/api/provider/statement";
class StatementRequestError extends Error {}

async function statementRequest(path: string, token: string, init: RequestInit = {}): Promise<Response> {
  const response = await authenticatedApiFetch(path, token, process.env.NEXT_PUBLIC_API_URL, init);
  if (response.ok) return response;
  if (response.status === 401) throw new ProviderRequestAccessError("session");
  if (response.status === 403) throw new StatementRequestError("Solo el titular de la cuenta puede ver el estado de cuenta.");
  throw new StatementRequestError("No pudimos cargar tu estado de cuenta. Inténtalo nuevamente.");
}

export async function requestStatement(
  token: string, month: string, paging: { limit: number; offset: number }, signal: AbortSignal,
): Promise<StatementPage> {
  const response = await statementRequest(`${STATEMENT_PATH}${statementQuery(month, paging)}`, token, {
    signal, headers: { Accept: "application/json" },
  });
  return response.json() as Promise<StatementPage>;
}

export async function requestStatementCsv(token: string, month: string): Promise<Blob> {
  const response = await statementRequest(`${STATEMENT_PATH}/export.csv${statementQuery(month)}`, token, {
    headers: { Accept: "text/csv" },
  });
  return response.blob();
}

export function statementErrorMessage(error: unknown) {
  if (error instanceof ProviderRequestAccessError) return accountAccessMessage(error.reason, "profile");
  if (error instanceof StatementRequestError) return error.message;
  return "No pudimos conectar con el servidor. Inténtalo nuevamente.";
}
